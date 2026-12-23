import { useRef, useState } from 'react'
import { maxBriefLength, uploadSizeError } from './build-inputs.js'
import libraryBrief from '../../examples/library/brief.md?raw'
import borrowing from '../../examples/library/docs/borrowing.md?raw'
import membership from '../../examples/library/docs/membership.md?raw'
import rentalBrief from '../../examples/rental/brief.md?raw'
import rateCard from '../../examples/rental/docs/rate-card.csv?raw'
import rentalTerms from '../../examples/rental/docs/rental-terms.md?raw'
import { ArrowRight, BookOpen, ChevronDown, Package, SlidersHorizontal } from 'lucide-react'
import { Collapsible, Switch } from 'radix-ui'
import { Button } from '@/components/ui/button'
import { InputGroup, InputGroupAddon, InputGroupTextarea } from '@/components/ui/input-group'
import { Label } from '@/components/ui/label'
import { SourceTray } from './SourceTray.jsx'
import { UploadStatus } from './UploadStatus.jsx'
import { Dialog, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { WorkspaceDialogContent } from './WorkspaceDialogContent.jsx'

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

export function BuildForm({ draft, onDraftChange, onSubmit, disabled, blockedReason, submitting, running, dark, upload, onCancelUpload, onEdit }) {
  const [replacement, setReplacement] = useState(null)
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

  function chooseStarter(starter) {
    if (brief.trim() || files.length) setReplacement(starter)
    else loadStarter(starter)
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
                <Button key={starter.name} type="button" size="sm" variant="secondary" disabled={submitting} onClick={() => chooseStarter(starter)}>
                  <Icon aria-hidden="true" />{starter.name}
                </Button>
              ))}
            </InputGroupAddon>
          </InputGroup>
          {briefError && <p id="brief-error" className="build-field-error" role="alert">{briefError}</p>}
        </div>
        <SourceTray files={files} onFiles={(nextFiles) => onDraftChange({ ...draft, files: nextFiles })}
          dark={dark} brief={brief} disabled={submitting} requiredError={sourcesMissing} chooseRef={fileButton} />
        <div className="builder-actions">
          <Collapsible.Root className="build-advanced" open={showAdvanced} onOpenChange={setShowAdvanced}>
            <Collapsible.Trigger asChild>
              <Button type="button" variant="ghost" className="build-advanced-trigger"
                aria-controls="build-advanced-options"
                aria-describedby={tournament ? 'prompt-comparison-status' : undefined}>
                <span className="build-advanced-icon"><SlidersHorizontal aria-hidden="true" /></span>
                <span className="build-advanced-title">Advanced options</span>
                {tournament && <span id="prompt-comparison-status" className="build-advanced-status" aria-hidden="true">
                  <span className="sr-only">Prompt comparison is </span>On
                </span>}
                <ChevronDown className="build-advanced-chevron" aria-hidden="true" />
              </Button>
            </Collapsible.Trigger>
            <Collapsible.Content id="build-advanced-options" forceMount inert={!showAdvanced} aria-hidden={!showAdvanced}>
              <div className="build-advanced-content">
                <div className="build-advanced-clip">
                  <div className="build-advanced-setting">
                    <div>
                      <Label htmlFor="build-tournament">Compare two candidate prompts</Label>
                      <p id="build-tournament-hint">Evaluate both prompts on the same checks. This can take longer.</p>
                    </div>
                    <Switch.Root id="build-tournament" className="build-advanced-switch" checked={tournament}
                      aria-describedby="build-tournament-hint" disabled={submitting}
                      onCheckedChange={(checked) => onDraftChange({ ...draft, tournament: checked })}>
                      <Switch.Thumb />
                    </Switch.Root>
                  </div>
                </div>
              </div>
            </Collapsible.Content>
          </Collapsible.Root>
          <div className="builder-footer">
            <UploadStatus upload={upload} fileCount={files.length} />
            {blockedReason && <small role="status">{blockedReason}</small>}
            <div className="build-submit-actions">
              {upload?.phase === 'sending' && <Button variant="ghost" type="button" onClick={onCancelUpload}>Cancel</Button>}
              {upload?.phase === 'failed' && <Button variant="ghost" type="button" onClick={() => { onEdit(); briefInput.current?.focus() }}>Edit draft</Button>}
              <Button type="submit" size="lg" disabled={disabled || submitting || running}>
                {submitting ? 'Starting…' : running ? 'Building…' : upload?.phase === 'failed' ? 'Retry build' : 'Build agent'}
                {!submitting && !running && <ArrowRight aria-hidden="true" />}
              </Button>
            </div>
          </div>
        </div>
      </form>
      <Dialog open={Boolean(replacement)} onOpenChange={open => { if (!open) setReplacement(null) }}>
        <WorkspaceDialogContent className="forge-modal starter-dialog">
          <DialogHeader>
            <DialogTitle>Replace your draft?</DialogTitle>
            <DialogDescription>This example will replace your current brief and selected documents.</DialogDescription>
          </DialogHeader>
          <div className="starter-documents">
            <strong>{replacement?.name}</strong>
            <p>{replacement?.files.map(([name]) => name).join(' · ')}</p>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setReplacement(null)}>Keep my draft</Button>
            <Button type="button" onClick={() => { loadStarter(replacement); setReplacement(null) }}>Replace with example</Button>
          </DialogFooter>
        </WorkspaceDialogContent>
      </Dialog>
    </section>
  )
}
