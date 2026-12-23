import { useLayoutEffect, useRef } from 'react'

export function useMovingIndicator(selector) {
  const ref = useRef(null)

  useLayoutEffect(() => {
    const track = ref.current
    if (!track) return

    function measure() {
      const target = track.querySelector(selector)
      track.toggleAttribute('data-indicator-visible', Boolean(target))
      if (!target) return
      const bounds = track.getBoundingClientRect()
      if (!bounds.width || !bounds.height) return
      const box = target.getBoundingClientRect()
      const scaleX = track.offsetWidth / bounds.width
      const scaleY = track.offsetHeight / bounds.height
      track.style.setProperty('--indicator-x', `${(box.left - bounds.left) * scaleX - track.clientLeft}px`)
      track.style.setProperty('--indicator-y', `${(box.top - bounds.top) * scaleY - track.clientTop}px`)
      track.style.setProperty('--indicator-width', `${target.offsetWidth}px`)
      track.style.setProperty('--indicator-height', `${target.offsetHeight}px`)
      track.setAttribute('data-indicator-ready', '')
    }

    const layout = new ResizeObserver(measure)
    function observeItems() {
      layout.disconnect()
      layout.observe(track)
      // Observing the animated underline would force a layout read every frame.
      for (const item of track.children) {
        if (!item.classList.contains('workspace-underline')) layout.observe(item)
      }
      measure()
    }
    const selection = new MutationObserver((changes) => {
      if (changes.some(change => change.type === 'childList' && change.target === track)) observeItems()
      else measure()
    })
    selection.observe(track, { childList: true, subtree: true, attributes: true, attributeFilter: ['aria-selected', 'aria-current'] })
    observeItems()
    return () => { selection.disconnect(); layout.disconnect() }
  }, [selector])

  return ref
}
