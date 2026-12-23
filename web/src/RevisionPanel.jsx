import { ArrowLeft, ArrowRight, CalendarClock, Check, ChevronRight, CircleCheck, FileText, ListChecks } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useLayoutEffect, useRef, useState } from 'react'
import { SourceTray } from './SourceTray.jsx'
import { UploadStatus } from './UploadStatus.jsx'
import { ForgeMotion } from './ForgeMotion.jsx'
import { SourceReader } from './IndexedPreview.jsx'
import { WorkspaceDialogContent } from './WorkspaceDialogContent.jsx'
import { runPresentation } from './run-progress.js'
import { WorkspaceDisclosure } from './WorkspaceDisclosure.jsx'
import { uploadSizeError } from './build-inputs.js'
import { caseTarget } from './run-next-action.js'
import branchHours from '../../examples/library/updates/branch-hours.md?raw'

const sampleBranchHours = { label: 'Use sample branch schedule', name: 'branch-hours.md', text: branchHours }

function RevisionSources({ busy, submitting, onRevise, dark, sources, upload, sampleSource, useSample }) {
  const [files, setFiles] = useState(() => useSample && sampleSource
    ? [new File([sampleSource.text], sampleSource.name, { type: 'text/markdown' })] : [])
  const [attempted, setAttempted] = useState(false)
  const chooseRef = useRef(null)

  function submit(event) {
    event.preventDefault()
    if (busy || submitting) return
    if (!files.length || uploadSizeError(files, '')) {
      setAttempted(true)
      chooseRef.current?.focus()
      return
    }
    onRevise(files)
  }

  return (
    <form className="revision-upload" hidden={submitting} onSubmit={submit} noValidate>
      <SourceTray files={files} onFiles={setFiles} existing={sources} dark={dark}
        disabled={busy || submitting} requiredError={attempted && !files.length} chooseRef={chooseRef}
        sampleSource={sampleSource} />
      {upload?.phase === 'failed' && <UploadStatus upload={upload} />}
      <Button type="submit" disabled={busy || submitting}>
        {submitting ? 'Starting…' : upload?.phase === 'failed' ? 'Retry replay' : 'Replay checks'}
      </Button>
    </form>
  )
}

function RevisionCases({ heading, ids, questions }) {
  if (!ids?.length) return null
  return (
    <>
      <h3>{heading}</h3>
      <ul>{ids.map((id) => (
        <li key={id} id={caseTarget('revision', id)} tabIndex={-1}>{questions.get(id) || id}</li>
      ))}</ul>
    </>
  )
}

function RevisionList({ heading, items }) {
  if (!items?.length) return null
  return (
    <>
      <h3>{heading}</h3>
      <ul>{items.map((item) => <li key={item}>{item}</li>)}</ul>
    </>
  )
}

const expectedBehavior = { answer: 'Answer', clarify: 'Ask for clarification', refuse: 'Decline' }
const checkOutcome = { pass: 'Passed', fail: 'Failed', unscored: 'Unscored' }

function RevisionSummary({ revision, job }) {
  const questions = new Map((revision.paired || []).map(({ case_id, question }) => [case_id, question]))
  for (const item of job.report?.remaining_failures || []) {
    if (item.question) questions.set(item.case_id, item.question)
  }
  return (
    <>
      <RevisionList heading="Topics that lost support" items={revision.lost_supported_topics} />
      {revision.new_evidence_checks?.length > 0 && (
        <WorkspaceDisclosure icon={ListChecks} label="New evidence checks" meta={revision.new_evidence_checks.length}>
          {revision.new_evidence_checks.map((check) => (
            <article key={check.case_id} id={caseTarget('source', check.case_id)} tabIndex={-1}>
              <h3>{check.question}</h3>
              <p>{checkOutcome[check.outcome] || 'Needs verification'}. {check.reason}</p>
              {check.response?.text && <p>{check.response.text}</p>}
            </article>
          ))}
        </WorkspaceDisclosure>
      )}
      {revision.schedule_verification_failures?.length > 0 && (
        <WorkspaceDisclosure icon={CalendarClock} label="Opening-hours checks that need review"
          meta={revision.schedule_verification_failures.length}>
          {revision.schedule_verification_failures.map((check) => (
            <article key={check.case_id} id={caseTarget('schedule', check.case_id)} tabIndex={-1}>
              <h3>{check.question}</h3>
              <p>{check.reason}</p>
              {check.response?.text && <p>{check.response.text}</p>}
            </article>
          ))}
        </WorkspaceDisclosure>
      )}
      <RevisionCases heading="Previously passing cases that now fail" ids={revision.regressions} questions={questions} />
      <RevisionCases heading="Cases that lost a verdict" ids={revision.newly_unscored} questions={questions} />
    </>
  )
}

function revisedChecks(revision) {
  const updates = { ...revision?.source_case_impacts, ...revision?.expected_scope_changes }
  return Object.entries(updates).filter(([, entry]) =>
    entry.unit_price_changed || entry.after_expected_status ||
    (entry.before_response?.text && entry.after_response?.text && entry.before_response.text !== entry.after_response.text))
}

function UpdatedChecks({ revision, onStage, versionNumber }) {
  const questions = new Map(revision.paired?.map(({ case_id, question }) => [case_id, question]))
  return <section className="updated-checks motion-enter">
    {revisedChecks(revision).map(([id, entry]) => (
      <article key={id}>
        <h3>{questions.get(id) || entry.topic || entry.after?.[0]?.part_number || id}</h3>
        {entry.after_expected_status && <p>{expectedBehavior[entry.before_expected_status]} → {expectedBehavior[entry.after_expected_status]} · {entry.verified ? 'Verified' : 'Needs verification'}</p>}
        {entry.unit_price_changed && <p>Catalogue price changed</p>}
        {entry.before_response?.text && <p>{entry.before_response.text}</p>}
        {entry.after_response?.text && <div className="updated-response">
          <strong>Version {versionNumber}</strong>
          <p>{entry.after_response.text}</p>
        </div>}
      </article>
    ))}
    <div className="revision-actions">
      <Button type="button" variant="outline" onClick={() => onStage('review')}><ArrowLeft />Back to review</Button>
    </div>
  </section>
}

function ReplayProgress({ job, upload, pollError, onStage, onResults }) {
  const progress = upload ? null : runPresentation(job, pollError, true)
  const finished = job.status === 'completed' && !upload
  const revision = job.revision
  const ready = finished && revision?.approval_eligible && progress.status === 'ready'
  const reviewing = !finished && progress?.stage >= 2
  const score = revision?.effective_score ?? job.report?.score
  const changes = revisedChecks(revision).length
  const changed = changes ? ' · ' + changes + (changes === 1 ? ' check changed' : ' checks changed') : ''
  const heading = upload ? (upload.phase === 'sending' ? 'Sending source files' : 'Starting replay')
    : finished ? ready ? 'Draft ready' : 'Review needed'
      : pollError ? progress.heading : progress.stage === 3 ? 'Preparing results'
        : reviewing ? 'Replaying checks' : 'Reading sources'
  const message = upload ? (upload.phase === 'sending' ? 'Uploading your updated documents.' : 'Waiting for the draft to start.')
    : finished ? ready && score ? score.passed + ' of ' + score.total + ' checks passed' + changed
      : revision?.approval_blockers?.[0] || progress.description || 'Review the results before using this draft.'
    : pollError ? 'Connection interrupted. Retrying…'
      : reviewing ? 'Comparing answers with the current version.' : 'Preparing a new version of your agent.'
  const count = progress?.count
  const percent = upload?.phase === 'sending' ? upload.progress : count ? count.checked * 100 / count.total : null
  return (
    <section className="replay-progress">
      <div className="replay-art">
        <ForgeMotion shape={ready ? 'tick' : reviewing || finished ? 'forge' : 'page'} />
      </div>
      <div className="replay-label" role="status" aria-atomic="true">
        <div className="motion-enter" key={heading}><h3>{heading}</h3><p>{message}</p></div>
      </div>
      {finished ? <div className="replay-actions">
        <Button type="button" variant="outline" onClick={() => onStage(null)}>View sources</Button>
        {revision ? <Button type="button" onClick={() => onStage('review')}>Review draft <ArrowRight /></Button>
          : <Button type="button" onClick={onResults}>Build results <ArrowRight /></Button>}
      </div> : <div className="replay-meter">
        <div role="progressbar" aria-label={heading} aria-valuenow={percent != null ? Math.round(percent) : undefined}>
          <span style={percent != null ? { transform: 'scaleX(' + percent / 100 + ')' } : undefined} />
        </div>
        {percent != null && <small>{count ? count.checked + ' of ' + count.total : percent + '%'}</small>}
      </div>}
    </section>
  )
}

function RevisionReview({ job, isCurrent, approved, saved, busy, canApprove, error, onApprove, onStage, loadPreview }) {
  const revision = job.revision
  const draft = !isCurrent && !approved
  const eligible = revision.approval_eligible === true && job.status === 'completed'
  const sources = job.requirements?.sources ?? []
  const topics = revision.newly_supported_topics ?? []
  const changes = revisedChecks(revision).length
  const score = revision.effective_score ?? job.report?.score
  const scoreLabel = score && <>
    {score.passed === score.total && <CircleCheck size={16} aria-hidden="true" />}
    <strong>{score.passed} of {score.total} checks passed</strong>
  </>
  return (
    <section className="revision-details motion-enter">
      {Object.entries(revision.source_changes || {}).map(([name, change]) => {
        const action = change.before == null ? 'Added' : change.after == null ? 'Removed' : 'Replaced'
        const file = sources.find(source => source.path === name)
        const content = <><FileText size={19} aria-hidden="true" /><span>{name}<small>{action}</small></span></>
        return file?.id ? <SourceReader key={name} source={file} sources={sources} load={loadPreview}>
          <button type="button" className="changed-source">{content}<ChevronRight size={15} aria-hidden="true" /></button>
        </SourceReader> : <div className="changed-source" key={name}>{content}</div>
      })}
      {changes ? <button type="button" className="revision-score" onClick={() => onStage('changes')}>
        {scoreLabel || <strong>Updated checks</strong>}
        <span>{changes} changed</span><ChevronRight size={15} aria-hidden="true" />
      </button> : score && <div className="revision-score">{scoreLabel}</div>}
      {topics.length > 0 && <p>Now covered · {topics.join(' · ')}</p>}
      <RevisionSummary revision={revision} job={job} />
      {draft && <RevisionList heading="Review required" items={revision.approval_blockers} />}
      {draft && eligible && !canApprove && <p>Start a new revision from the latest version before approving these changes.</p>}
      {draft && eligible && canApprove && !saved && !error && <p role="status">Saving this draft in your browser before approval…</p>}
      {error && <p role="alert">{error}</p>}
      <div className="revision-actions">
        {draft && eligible && canApprove ?
          <Button type="button" disabled={busy || !saved} onClick={onApprove}><Check />Approve revision</Button>
          : <Button type="button" onClick={() => onStage(null)}>Done</Button>}
      </div>
    </section>
  )
}

export function RevisionPanel({
  job, isCurrent, approved = false, canApprove, saved, busy, submitting, onRevise, onApprove, stage, onStage, dark, upload,
  libraryExample, loadPreview, onResults, error, pollError, versionNumber,
}) {
  const previous = useRef(null)
  const dialog = useRef(null)
  const returnFocus = useRef(null)
  const mode = stage || previous.current
  const review = mode === 'review' && !!job.revision
  const changes = mode === 'changes' && !!job.revision
  const editing = mode === 'edit' || mode === 'schedule'
  const replay = mode === 'replay' || (editing && submitting)
  const sources = job.requirements?.sources ?? []
  const sample = libraryExample && !sources.some(({ path }) => path.toLowerCase() === sampleBranchHours.name)
  const heading = changes ? revisedChecks(job.revision).length === 1 ? 'Updated check' : 'Updated checks'
    : review ? approved ? 'Version ' + versionNumber + ' changes' : 'Review draft' : 'Update sources'
  useLayoutEffect(() => {
    if (!stage) return
    previous.current = stage
    if (replay || review || changes) {
      const panel = dialog.current
      panel?.scrollTo(0, 0)
      panel?.querySelector('[data-slot=dialog-title]')?.focus({ preventScroll: true })
    }
  }, [stage, replay, review, changes])
  return (
    <Dialog open={Boolean(stage)} onOpenChange={open => {
      if (!open && !submitting) {
        if (replay && job.status === 'running') onResults()
        else onStage(null)
      }
    }}>
      <WorkspaceDialogContent ref={dialog} className="forge-modal source-dialog" data-view={review || changes ? 'review' : replay ? 'replay' : 'edit'}
        showCloseButton={!submitting} onOpenAutoFocus={event => {
          returnFocus.current = document.activeElement
          event.preventDefault()
          event.target.querySelector('[data-slot=dialog-title]')?.focus({ preventScroll: true })
        }}
        onCloseAutoFocus={event => {
          event.preventDefault()
          const target = returnFocus.current
          if (target?.isConnected && !target.disabled) target.focus({ preventScroll: true })
          else document.getElementById('readiness-heading')?.focus({ preventScroll: true })
        }}>
        <DialogHeader>
          <DialogTitle tabIndex={-1}><span id={review ? 'revision-heading' : undefined}>{heading}</span></DialogTitle>
          <DialogDescription className={replay || changes ? 'sr-only' : undefined}>
            {changes ? 'Compare the previous and updated answers.' : review ? approved ? 'These source changes were approved for this version.'
              : 'Your current agent stays in use until you approve this draft.'
              : 'Run the same checks on a draft with your updated files.'}
          </DialogDescription>
        </DialogHeader>
        {editing && <RevisionSources busy={busy} submitting={submitting} onRevise={onRevise} dark={dark}
          sources={sources} upload={upload} sampleSource={sample ? sampleBranchHours : undefined} useSample={mode === 'schedule'} />}
        {replay && <ReplayProgress job={job} upload={editing ? upload : null} pollError={pollError}
          onStage={onStage} onResults={onResults} />}
        {changes && <UpdatedChecks revision={job.revision} onStage={onStage} versionNumber={versionNumber} />}
        {review && <RevisionReview job={job} isCurrent={isCurrent} approved={approved} canApprove={canApprove}
          saved={saved} busy={busy} onApprove={onApprove} onStage={onStage} loadPreview={loadPreview} error={error} />}
      </WorkspaceDialogContent>
    </Dialog>
  )
}
