import { Component } from 'react'
import { cascadeDuration, rowFrames, underlineFrames } from './workspace-cascade.js'

const order = ['chat', 'sources', 'overview']
const rows = [
  '.workspace-insights > :not(.workspace-row-list)', '.workspace-insights > .workspace-row-list > li',
  '.chat-welcome', '.chat-question', '.chat-avatar', '.chat-response-label', '.chat-reply > p',
  '.chat-citations', '.chat-arrived > .chat-copy', '.chat-arrived > .chat-topics', '.chat-clarification',
  '.chat-failure', '.chat-wait', '.chat-dock', '.chat-draft-note',
].join(',')
const entrances = new Set(['detail-arrive', 'chat-accessory', 'chat-mark'])

// Radix unmounts the previous panel. Keep only its inert visual copy, at its
// original width and scroll position, while the real panel takes focus.
function snapshot(pane, frame) {
  const stage = frame.querySelector('.workspace-main').getBoundingClientRect()
  const header = frame.querySelector('.workspace-header').getBoundingClientRect()
  const bounds = (pane.querySelector('.workspace-insights') || pane).getBoundingClientRect()
  const exit = document.createElement('div')
  exit.className = 'workspace-exit'
  exit.inert = true
  exit.setAttribute('aria-hidden', 'true')
  Object.assign(exit.style, {
    left: `${stage.left - frame.getBoundingClientRect().left}px`,
    top: `${header.height}px`, width: `${stage.width}px`,
  })
  const copy = pane.cloneNode(true)
  exit.append(copy)
  copy.removeAttribute('role')
  // SVG gradients use unique local IDs. Keep those references intact.
  for (const el of exit.querySelectorAll('[id]:not(svg *)')) el.removeAttribute('id')
  Object.assign(copy.style, {
    left: `${bounds.left - stage.left}px`, top: `${bounds.top - header.bottom}px`,
    width: `${bounds.width}px`, height: `${bounds.height}px`,
  })
  const canvas = pane.querySelector('.ghost-fibers-backdrop canvas')
  if (canvas?.width && canvas.height) {
    const backdrop = copy.querySelector('.ghost-fibers-backdrop')
    exit.prepend(backdrop)
    backdrop.style.height = `${stage.height}px`
    canvas.dispatchEvent(new Event('workspace-snapshot'))
    backdrop.querySelector('canvas').getContext('2d')?.drawImage(canvas, 0, 0)
  }
  return { exit, scroll: pane.querySelector('.chat-flow')?.scrollTop }
}

function measure(pane, top, height) {
  return Array.from(pane.querySelectorAll(rows), element => {
    const rect = element.getBoundingClientRect()
    if (!rect.height || rect.bottom < top - 16 || rect.top > top + height + 16) return null
    return { element, position: (rect.top - top + rect.height * .36) / height }
  }).filter(Boolean)
}

function linePosition(line) {
  const rect = line.getBoundingClientRect()
  return { x: rect.left - line.parentElement.getBoundingClientRect().left - line.offsetLeft, width: rect.width }
}

function destination(line) {
  const track = line.parentElement
  const tab = track.querySelector('[aria-selected=true]')
  const bounds = track.getBoundingClientRect()
  const x = (tab.getBoundingClientRect().left - bounds.left) * track.offsetWidth / bounds.width
  return { x, width: tab.offsetWidth - 2 * line.offsetLeft }
}

export class WorkspaceCascade extends Component {
  render() {
    return this.props.children
  }

  getSnapshotBeforeUpdate(previous) {
    const { frame, view, run } = this.props
    if (!run || previous.run !== run || previous.view === view) return null
    const pane = frame.current.querySelector('.workspace-main .workspace-pane')
    const line = frame.current.querySelector('.workspace-underline')
    if (!pane || !line?.animate || !line.offsetWidth || matchMedia('(prefers-reduced-motion: reduce)').matches) return null

    const active = this.active
    const progress = active && active.clock.currentTime / active.duration
    // A reversal reuses the original timeline. A third tab continues from
    // whichever pane was dominant when the request arrived.
    const reverse = active && (view === active.from || view === active.to)
    const returning = reverse && view === active.from
    if (reverse && (returning ? progress < .055 : progress > .95)) return null
    let visible = previous.view
    if (active && !reverse) visible = progress < .34 ? active.from : active.to
    const outgoing = visible === previous.view ? snapshot(pane, frame.current) : active.outgoing
    return {
      outgoing, line, start: reverse ? active.start : linePosition(line), end: reverse ? active.end : null,
      from: reverse ? active.from : visible, to: reverse ? active.to : view,
      duration: reverse ? active.duration : cascadeDuration * (active ? .78 : 1),
      time: reverse ? active.clock.currentTime : 0, rate: reverse ? (returning ? -1.17 : 1.05) : 1,
    }
  }

  componentDidUpdate(previous, _, next) {
    const { frame, view, run } = this.props
    if (previous.view === view && previous.run === run) return
    this.stop()
    if (!run || previous.run !== run) return
    const main = frame.current.querySelector('.workspace-main')
    const pane = main.querySelector('.workspace-pane')
    if (!pane) return
    // Radix resets animation-duration after mount. Opt this panel out of the
    // default pane entrance so a later render cannot restart it mid-switch.
    pane.style.animationName = 'none'
    // Resolve the legacy column resize and mount animations once, without
    // changing the motion of later messages, filters or first page loads.
    for (const animation of main.getAnimations({ subtree: true })) {
      if ((animation.transitionProperty === 'max-width' && animation.effect.target === main.firstElementChild)
        || entrances.has(animation.animationName)) animation.finish()
    }
    if (!next) return
    const { line, outgoing, from, to, duration, time, rate } = next
    next.end ??= destination(line)
    frame.current.append(outgoing.exit)
    if (outgoing.scroll) outgoing.exit.querySelector('.chat-flow').scrollTop = outgoing.scroll

    const stage = main.getBoundingClientRect()
    const height = Math.max(1, window.innerHeight - stage.top - window.scrollY)
    const direction = Math.sign(order.indexOf(to) - order.indexOf(from))
    const leaving = measure(outgoing.exit, stage.top, height)
    const arriving = measure(pane, stage.top, height)
    const animations = []
    function play(element, frames) {
      const animation = element.animate(frames, { id: 'workspace-cascade', duration, easing: 'linear', fill: 'both' })
      if (rate !== 1) {
        animation.currentTime = time
        animation.playbackRate = rate
      }
      animations.push(animation)
      return animation
    }
    const clock = play(line, underlineFrames(next.start, next.end))
    for (const { element, position } of leaving) play(element, rowFrames(position, direction, view === from, stage.width))
    for (const { element, position } of arriving) play(element, rowFrames(position, direction, view === to, stage.width))
    const backdrop = outgoing.exit.querySelector('.ghost-fibers-backdrop') || pane.querySelector('.ghost-fibers-backdrop')
    if (backdrop) {
      const frames = rowFrames(.5, direction, to === 'chat', stage.width)
      play(backdrop, frames.map(({ offset, opacity, easing }) => ({ offset, opacity, easing })))
    }

    this.active = { ...next, clock, animations }
    Promise.allSettled(animations.map(animation => animation.finished)).then(() => {
      if (this.active?.clock === clock) this.stop()
    })
  }

  stop() {
    if (!this.active) return
    for (const animation of this.active.animations) animation.cancel()
    this.active.outgoing.exit.remove()
    this.active = null
  }

  componentWillUnmount() {
    this.stop()
  }
}
