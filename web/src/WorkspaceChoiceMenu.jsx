import { useRef } from 'react'
import { Check, ChevronDown } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { WorkspaceDialogContent } from './WorkspaceDialogContent.jsx'

export function WorkspaceMenu({ label, trigger, items }) {
  const selection = useRef(null)
  const opener = useRef(null)

  function move(event) {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return
    const rows = Array.from(event.currentTarget.querySelectorAll('button:enabled'))
    if (!rows.length) return
    event.preventDefault()
    const current = rows.indexOf(document.activeElement)
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? rows.length - 1
      : (current + (event.key === 'ArrowDown' ? 1 : -1) + rows.length) % rows.length
    rows[next].focus()
  }

  return (
    <Dialog>
      <DialogTrigger asChild ref={opener}>{trigger}</DialogTrigger>
      <WorkspaceDialogContent className="forge-modal workspace-choices" aria-describedby={undefined}
        onOpenAutoFocus={event => {
          const current = event.target.querySelector('[aria-pressed=true]')
          if (current) { event.preventDefault(); current.focus() }
        }}
        onCloseAutoFocus={event => {
          // Finish closing this focus scope before opening a reader or confirmation.
          const chosen = selection.current
          selection.current = null
          if (chosen) {
            event.preventDefault()
            opener.current?.focus({ preventScroll: true })
            chosen()
          }
        }}>
        <DialogHeader><DialogTitle>{label}</DialogTitle></DialogHeader>
        <div className="choice-list" onKeyDown={move}>
          {items.map(({ id, text, note, icon: Icon, disabled, selected, action }) => (
            <DialogClose asChild key={id ?? text}>
              <button type="button" className="workspace-choice" disabled={disabled} aria-pressed={selected}
                onClick={() => { selection.current = action }}>
                {Icon && <Icon aria-hidden="true" />}<span>{text}</span>
                {note != null && <small>{note}</small>}{selected && <Check aria-hidden="true" />}
              </button>
            </DialogClose>
          ))}
        </div>
      </WorkspaceDialogContent>
    </Dialog>
  )
}

export function WorkspaceChoiceMenu({ label, value, options, onChange, className, children }) {
  const selected = options.find(([id]) => id === value)?.[1]
  return <WorkspaceMenu label={label === 'Filter evaluation checks' ? 'Evaluation checks' : label}
    trigger={<Button type="button" size="sm" variant="outline" className={className} aria-label={label} title={selected}>
      {children ?? selected}<ChevronDown aria-hidden="true" />
    </Button>}
    items={options.map(([id, text, note]) => ({
      id, text, note, selected: id === value, action: () => { if (id !== value) onChange(id) },
    }))} />
}
