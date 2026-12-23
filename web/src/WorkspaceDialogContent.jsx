import { useRef } from 'react'
import { DialogContent } from '@/components/ui/dialog'

// Keep Radix in charge of focus, Escape and dismissal. Only the top of a
// phone sheet is a drag target so swipes in a long document still scroll.
export function WorkspaceDialogContent({ className = '', ...props }) {
  const start = useRef(null)
  function begin(event) {
    const panel = event.currentTarget
    if (!event.isPrimary || event.button !== 0 || !matchMedia('(max-width: 620px)').matches ||
        event.target.closest('button, a, input, select, textarea') ||
        !panel.querySelector(':scope > [data-slot=dialog-close]')) return
    if (!event.target.closest('[data-slot=dialog-header]') && event.clientY - panel.getBoundingClientRect().top > 24) return
    start.current = event.clientY
    panel.setPointerCapture(event.pointerId)
  }

  function move(event) {
    if (start.current == null || !event.isPrimary) return
    event.currentTarget.style.translate = '0 ' + Math.max(0, event.clientY - start.current) + 'px'
  }

  function end(event) {
    if (start.current == null || !event.isPrimary) return
    const panel = event.currentTarget
    const distance = Math.max(0, event.clientY - start.current)
    start.current = null
    panel.style.translate = ''
    if (event.type === 'pointerup' && distance > 68) {
      panel.style.setProperty('--sheet-start', distance + 'px')
      panel.querySelector(':scope > [data-slot=dialog-close]')?.click()
    } else if (distance && !matchMedia('(prefers-reduced-motion: reduce)').matches) {
      panel.animate([{ translate: '0 ' + distance + 'px' }, { translate: '0 0' }],
        { duration: 220, easing: 'cubic-bezier(.2,.72,.2,1)' })
    }
  }
  return <DialogContent {...props} className={`workspace-dialog ${className}`}
    onPointerDown={begin} onPointerMove={move} onPointerUp={end} onPointerCancel={end} onLostPointerCapture={end} />
}
