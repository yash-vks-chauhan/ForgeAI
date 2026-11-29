import { useRef, useState } from 'react'
import { maxBriefLength, uploadSizeError } from './build-inputs.js'
import libraryBrief from '../../examples/library/brief.md?raw'
import borrowing from '../../examples/library/docs/borrowing.md?raw'
import membership from '../../examples/library/docs/membership.md?raw'
import rentalBrief from '../../examples/rental/brief.md?raw'
import rateCard from '../../examples/rental/docs/rate-card.csv?raw'
import rentalTerms from '../../examples/rental/docs/rental-terms.md?raw'
import { BookOpen, Package, SlidersHorizontal } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { InputGroup, InputGroupAddon, InputGroupTextarea } from '@/components/ui/input-group'
import { SourceTray } from './SourceTray.jsx'
import { UploadStatus } from './UploadStatus.jsx'

const starters = [
  {
    name: 'Library example', icon: BookOpen,
    brief: libraryBrief,
    files: [
      ['borrowing.md', borrowing, 'text/markdown'],
      ['membership.md', membership, 'text/markdown'],
    ],
  },
  {
    name: 'Equipment rental example', icon: Package,
    brief: rentalBrief,
    files: [
      ['rate-card.csv', rateCard, 'text/csv'],
      ['rental-terms.md', rentalTerms, 'text/markdown'],
    ],
  },
]

export function BuildForm({ draft, onDraftChange, onSubmit, disabled, blockedReason, submitting, running, dark, upload }) {
  const [attempted, setAttempted] = useState(false)
  const [showAdvanced, setShowAdvanced] = useState(draft.tournament)
  const briefInput = useRef(null)
  const fileButton = useRef(null)
  const { brief, files, tournament } = draft
  const briefProblem = !brief.trim() ? 'Enter a brief.' :
    brief.length > maxBriefLength ? `Keep the brief within ${maxBriefLength.toLocaleString()} characters.` : null
  const briefError = attempted && briefProblem
  const sourcesMissing = attempted && !files.length
  const sizeError = uploadSizeError(files, brief)

  function loadStarter(starter) {
    const exampleFiles = starter.files.map(([name, content, type]) => new File([content], name, { type }))
    onDraftChange({ ...draft, brief: starter.brief.trim(), files: exampleFiles })
    setAttempted(false)
    briefInput.current?.focus()
  }

  function submit(event) {
    event.preventDefault()
    if (disabled || submitting || running) return
    if (briefProblem || !files.length || sizeError) {
      setAttempted(true)
      if (briefProblem) briefInput.current?.focus()
      else fileButton.current?.focus()
      return
    }
    onSubmit(event)
  }

  return (
    <section className="builder-panel" aria-labelledby="build-heading">
      <div className="page-title builder-title">
        <h1 id="build-heading">Build an agent</h1>
        <p>Describe its job and add the documents it can use.</p>
      </div>
      <form className="builder-form" onSubmit={submit} noValidate>
        <div className="build-field">
          <label htmlFor="brief">Agent brief</label>
          <InputGroup className="brief-composer">
            <InputGroupTextarea
              ref={briefInput} id="brief" name="brief" rows={3} maxLength={maxBriefLength}
              placeholder="What should your agent help with?"
              value={brief} onChange={(event) => onDraftChange({ ...draft, brief: event.target.value })}
              required disabled={submitting} aria-invalid={Boolean(briefError) || undefined}
              aria-describedby={briefError ? 'brief-error' : undefined}
            />
            <InputGroupAddon align="block-end" className="builder-starters">
              {starters.map(({ icon: Icon, ...starter }) => (
                <Button key={starter.name} type="button" size="sm" variant="secondary" disabled={submitting} onClick={() => loadStarter(starter)}>
                  <Icon aria-hidden="true" />{starter.name}
                </Button>
              ))}
            </InputGroupAddon>
          </InputGroup>
          {briefError && <p id="brief-error" className="build-field-error" role="alert">{briefError}</p>}
        </div>
        <SourceTray files={files} onFiles={(nextFiles) => onDraftChange({ ...draft, files: nextFiles })}
          dark={dark} brief={brief} disabled={submitting} requiredError={sourcesMissing} chooseRef={fileButton} />
        <UploadStatus upload={upload} />
        <div className="builder-footer">
          <details className="build-advanced" open={showAdvanced} onToggle={(event) => setShowAdvanced(event.currentTarget.open)}>
            <summary><SlidersHorizontal size={15} aria-hidden="true" />Advanced options</summary>
            <label className="checkbox">
              <input
                type="checkbox" name="tournament" checked={tournament} disabled={submitting}
                onChange={(event) => onDraftChange({ ...draft, tournament: event.target.checked })}
              />
              Compare two candidate prompts
            </label>
          </details>
          <Button type="submit" size="lg" disabled={disabled || submitting || running}>
            {submitting ? 'Starting…' : running ? 'Building…' : upload?.phase === 'failed' ? 'Retry build' : 'Build agent'}
          </Button>
        </div>
        {blockedReason && <small role="status">{blockedReason}</small>}
      </form>
    </section>
  )
}
