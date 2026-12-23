import { useLayoutEffect, useRef, useState } from 'react'
import { ChevronDown, CircleCheck } from 'lucide-react'
import { Dialog, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { WorkspaceDialogContent as DialogContent } from './WorkspaceDialogContent.jsx'
import documentArt from '../design/forgeai-readiness-documents.webp'
import resultArt from '../design/forgeai-result-seal.svg'

// The overview and its matching page use the same artwork and alignment.
export function DetailHeading({ id, title, caption, results = false, action, statusIcon: Status = CircleCheck }) {
  const Heading = id ? 'h2' : 'h3'
  return <div className="detail-heading-row">
    <img alt="" width={66} height={66} src={results ? resultArt : documentArt} />
    <div>
      <Heading id={id} tabIndex={id ? -1 : undefined}>{title}</Heading>
      {caption && <span>{id && Status && <Status size={14} aria-hidden="true" />}{caption}</span>}
    </div>
    {action}
  </div>
}

// Snapshot the mobile sheet before a section, check or passage changes. The
// next layout tells us how tall the replacement content actually needs to be.
export function useSheetResize() {
  const pending = useRef(null)
  useLayoutEffect(() => {
    if (!pending.current) return
    const { dialog, previous } = pending.current
    pending.current = null
    const next = dialog.offsetHeight
    if (Math.abs(next - previous) > 3) {
      dialog.animate([{ height: previous + 'px' }, { height: next + 'px' }],
        { id: 'detail-resize', duration: 210, easing: 'cubic-bezier(.2,.72,.2,1)' })
    }
  })

  return element => {
    if (!matchMedia('(max-width: 620px) and (prefers-reduced-motion: no-preference)').matches) return
    const dialog = element?.closest('.workspace-detail-panel')
    if (!dialog?.animate) return
    pending.current = { dialog, previous: dialog.offsetHeight }
    dialog.getAnimations().find(animation => animation.id === 'detail-resize')?.cancel()
  }
}

function DetailSections({ title, initialId, sections, action }) {
  const [selection, setSelection] = useState(initialId)
  const active = sections.find(item => item.id === selection) ?? sections[0]
  const rail = useRef(null)
  const picker = useRef(null)
  const body = useRef(null)
  const resize = useSheetResize()
  const focusNavigation = useRef(false)

  function select(id, fromBody = false) {
    if (id === active.id) return
    resize(body.current)
    focusNavigation.current = fromBody
    setSelection(id)
  }

  useLayoutEffect(() => {
    body.current.scrollTop = 0
    if (focusNavigation.current) {
      const target = picker.current?.offsetWidth ? picker.current : rail.current?.querySelector('[aria-pressed=true]')
      target?.focus({ preventScroll: true })
      focusNavigation.current = false
    }
  }, [active.id])

  const multiple = sections.length > 1
  return <div className="detail-sections">
    <nav className="detail-rail" aria-label={title + ' sections'} ref={rail}>
      {sections.map(({ id, label, icon: Icon, group }) => <div key={id}>
        {group && <p>{group}</p>}
        <button type="button" aria-pressed={active.id === id} onClick={() => select(id)}>
          {Icon && <Icon size={16} aria-hidden="true" />}<span>{label}</span>
        </button>
      </div>)}
      {action && <div className="detail-action-area">{action}</div>}
    </nav>
    <div className="detail-stage">
      {multiple && <label className="detail-picker">
        <select ref={picker} value={active.id} aria-label="Choose section" onChange={event => select(event.target.value)}>
          {sections.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
        </select>
        <ChevronDown aria-hidden="true" size={15} />
      </label>}
      <div ref={body} className="detail-contents">
        <section className="detail-page" aria-label={active.label} key={active.id}>
          {typeof active.content === 'function' ? active.content(id => select(id, true)) : active.content}
        </section>
      </div>
      {action && !active.hideMobileAction && <div className="detail-bottom">{action}</div>}
    </div>
  </div>
}

export function WorkspaceDetailPanel({ title, description, trigger, sections, initialId, action,
  compact = false, open, onOpenChange, returnFocus, onAfterClose }) {
  const opener = useRef(null)
  return <Dialog open={open} onOpenChange={onOpenChange}>
    {trigger && <DialogTrigger asChild>{trigger}</DialogTrigger>}
    <DialogContent className="forge-modal workspace-detail-panel" data-compact={compact}
      onOpenAutoFocus={event => {
        opener.current = document.activeElement
        event.preventDefault()
        event.target.querySelector('[data-slot=dialog-title]').focus({ preventScroll: true })
      }}
      onCloseAutoFocus={event => {
        const target = returnFocus?.current ?? (!trigger && opener.current)
        if (target?.isConnected) {
          event.preventDefault()
          target.focus({ preventScroll: true })
        }
        onAfterClose?.()
      }}>
      <DialogHeader>
        <DialogTitle tabIndex={-1}>{title}</DialogTitle>
        <DialogDescription className="sr-only">{description || title}</DialogDescription>
      </DialogHeader>
      <DetailSections title={title} sections={sections} initialId={initialId} action={action} />
    </DialogContent>
  </Dialog>
}
