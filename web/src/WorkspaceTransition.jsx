import { Component } from 'react'
import { arcDuration, arcEasing, arcFrames, lensEasing, lensSweep, underlineFrames } from './workspace-transition.js'

const order = ['chat', 'sources', 'overview']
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

export class WorkspaceTransition extends Component {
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
    const time = active?.clock.currentTime ?? 0
    const progress = active && time / active.duration
    // A reversal reuses the original timeline. A third tab continues from
    // whichever pane was dominant when the request arrived.
    const reverse = active && (view === active.from || view === active.to)
    const returning = reverse && view === active.from
    if (reverse && (returning ? progress < .055 : progress > .95)) return null
    let visible = previous.view
    if (active && !reverse) visible = progress < .295 ? active.from : active.to
    // Measure the live underline before cancelling, but copy the outgoing
    // panel at rest so its current rotation isn't applied a second time.
    const start = reverse ? active.start : linePosition(line)
    this.stop()
    const outgoing = visible === previous.view ? snapshot(pane, frame.current) : active.outgoing
    return {
      outgoing, line, start, end: reverse ? active.end : null,
      from: reverse ? active.from : visible, to: reverse ? active.to : view,
      duration: reverse ? active.duration : arcDuration * (active ? .78 : 1),
      time: reverse ? time : 0, rate: reverse ? (returning ? -1.17 : 1.05) : 1,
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
    main.setAttribute('data-arc', '')
    frame.current.append(outgoing.exit)
    if (outgoing.scroll) outgoing.exit.querySelector('.chat-flow').scrollTop = outgoing.scroll

    const bounds = main.getBoundingClientRect()
    const previousPane = outgoing.exit.querySelector('.workspace-pane')
    // Keep the gap between columns bounded on wide screens. Their combined
    // half widths plus the workspace gutters define one step around the arc.
    const gutters = parseFloat(getComputedStyle(main).paddingInlineStart) * 2
    const stage = {
      left: bounds.left, top: bounds.top, width: bounds.width,
      span: Math.min(bounds.width, (previousPane.offsetWidth + pane.offsetWidth) / 2 + gutters + 1),
      height: Math.max(1, Math.min(bounds.height, window.innerHeight - bounds.top - window.scrollY)),
    }
    const direction = Math.sign(order.indexOf(to) - order.indexOf(from))
    const tabCenter = line.parentElement.getBoundingClientRect().left + line.offsetLeft + next.end.x + next.end.width / 2
    const animations = []
    function play(element, frames, easing = arcEasing) {
      const animation = element.animate(frames, { id: 'workspace-arc', duration, easing, fill: 'both' })
      if (rate !== 1) {
        animation.currentTime = time
        animation.playbackRate = rate
      }
      animations.push(animation)
      return animation
    }

    // Keep the full-width WebGL backdrop independent of the narrower chat.
    // Read every box before animating to avoid forcing layout between faces.
    const measure = (panel, entering) => Array.from(panel.children, element => ({
      element, entering, rect: element.getBoundingClientRect(),
    }))
    const faces = [...measure(previousPane, view === from), ...measure(pane, view === to)]
    const clock = play(line, underlineFrames(next.start, next.end))
    const lenses = []
    for (const { element, entering, rect } of faces) {
      if (!rect.height || element.classList.contains('ghost-fibers-backdrop')) continue
      play(element, arcFrames(stage, rect, direction, entering))
      if (entering && globalThis.CSS?.registerProperty) {
        // Keep the gradient static. Only its radius interpolates.
        const { maskImage, frames } = lensSweep(stage, rect, tabCenter)
        element.style.maskImage = maskImage
        lenses.push(element)
        play(element, frames, lensEasing)
      }
    }
    const backdrop = outgoing.exit.querySelector('.ghost-fibers-backdrop') || pane.querySelector('.ghost-fibers-backdrop')
    if (backdrop) play(backdrop, (to === 'chat' ? [0, 1] : [1, 0]).map(opacity => ({ opacity })), lensEasing)

    this.active = { ...next, clock, animations, main, lenses }
    const resize = new ResizeObserver(() => {
      if (this.active?.clock === clock && Math.abs(main.offsetWidth - stage.width) > 1) this.stop()
    })
    resize.observe(main)
    this.active.resize = resize
    Promise.allSettled(animations.map(animation => animation.finished)).then(() => {
      if (this.active?.clock === clock) this.stop()
    })
  }

  stop() {
    if (!this.active) return
    this.active.resize.disconnect()
    this.active.main.removeAttribute('data-arc')
    for (const element of this.active.lenses) element.style.removeProperty('mask-image')
    for (const animation of this.active.animations) animation.cancel()
    this.active.outgoing.exit.remove()
    this.active = null
  }

  componentWillUnmount() {
    this.stop()
  }
}
