import { CalendarClock, FileDiff, ListChecks, ReceiptText } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useRef, useState } from 'react'
import { SourceTray } from './SourceTray.jsx'
import { UploadStatus } from './UploadStatus.jsx'
import { WorkspaceDisclosure } from './WorkspaceDisclosure.jsx'
import { uploadSizeError } from './build-inputs.js'
import { caseTarget } from './run-next-action.js'
import branchHours from '../../examples/library/updates/branch-hours.md?raw'

const sampleBranchHours = { label: 'Use sample branch schedule', name: 'branch-hours.md', text: branchHours }

function RevisionSources({ busy, submitting, onRevise, dark, sources, upload, sampleSource }) {
  const [files, setFiles] = useState([])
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
    <form className="revision-upload" onSubmit={submit} noValidate>
      <SourceTray files={files} onFiles={setFiles} existing={sources} dark={dark}
        disabled={busy || submitting} requiredError={attempted && !files.length} chooseRef={chooseRef}
        sampleSource={sampleSource} />
      <UploadStatus upload={upload} />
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
  const files = Object.entries(revision.source_changes || {}).map(([name, change]) => {
    const action = change.before == null ? 'Added' : change.after == null ? 'Removed' : 'Replaced'
    return `${action} ${name}`
  })
  const questions = new Map((revision.paired || []).map(({ case_id, question }) => [case_id, question]))
  for (const item of job.report?.remaining_failures || []) {
    if (item.question) questions.set(item.case_id, item.question)
  }
  const expectations = Object.entries(revision.expected_scope_changes || {})
  const changedQuotes = Object.entries(revision.source_case_impacts || {}).filter(
    ([, impact]) => impact.unit_price_changed,
  )

  return (
    <>
      <RevisionList heading="Source changes" items={files} />
      <RevisionList heading="Newly supported topics" items={revision.newly_supported_topics} />
      <RevisionList heading="Topics that lost support" items={revision.lost_supported_topics} />
      {expectations.length > 0 && (
        <WorkspaceDisclosure icon={FileDiff} label="Changed test expectations" meta={expectations.length}>
          <ul>
            {expectations.map(([id, change]) => (
              <li key={id}>
                <strong>{change.topic}</strong>
                <p>{expectedBehavior[change.before_expected_status]} → {expectedBehavior[change.after_expected_status]} · {change.verified ? 'Verified' : 'Needs verification'}</p>
              </li>
            ))}
          </ul>
        </WorkspaceDisclosure>
      )}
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
      {changedQuotes.length > 0 && (
        <WorkspaceDisclosure icon={ReceiptText} label="Changed catalogue quotes" meta={changedQuotes.length}>
          {changedQuotes.map(([id, impact]) => (
            <article key={id}>
              <h3>{questions.get(id) || impact.after?.[0]?.part_number || id}</h3>
              {impact.before_response?.text && <p><strong>Before</strong>{'\n'}{impact.before_response.text}</p>}
              {impact.after_response?.text && <p><strong>After</strong>{'\n'}{impact.after_response.text}</p>}
            </article>
          ))}
        </WorkspaceDisclosure>
      )}
      <RevisionCases heading="Previously passing cases that now fail" ids={revision.regressions} questions={questions} />
      <RevisionCases heading="Cases that lost a verdict" ids={revision.newly_unscored} questions={questions} />
    </>
  )
}

export function RevisionPanel({
  job, isCurrent, approved = false, canApprove, saved, busy, submitting, onRevise, onApprove, open, onOpenChange, dark, upload,
  libraryExample,
}) {
  const showUploader = isCurrent && job?.can_revise === true
  const revision = job?.revision
  if (!showUploader && !revision) return null

  const heading = revision
    ? (isCurrent ? 'Current source revision' : approved ? 'Previously approved revision' : 'Draft source revision')
    : 'Update sources'
  const isDraft = revision && !isCurrent && !approved
  const eligible = job.status === 'completed' && revision?.approval_eligible === true
  const sources = job.requirements?.sources ?? []
  const sampleSource = libraryExample && !sources.some(({ path }) => path.toLowerCase() === sampleBranchHours.name)
    ? sampleBranchHours : undefined

  return (
    <>
    {revision && <section className="revision-details" aria-labelledby="revision-heading">
      <h2 id="revision-heading" tabIndex={-1}>{heading}</h2>
      {isDraft && <p>The workspace uses the current agent until you approve a revision.</p>}
      {revision?.effective_score && (
        <p>
          <strong>{revision.effective_score.passed}/{revision.effective_score.total} current checks passed.</strong>{' '}
          {eligible ? 'Meets the approval checks.' : 'Review the issues below before using this revision.'}
        </p>
      )}
      {revision && <RevisionSummary revision={revision} job={job} />}
      {isDraft && <RevisionList heading="Review required" items={revision.approval_blockers} />}
      {isDraft && eligible && canApprove && (
        <>
          <Button type="button" disabled={busy || submitting || !saved} onClick={onApprove}>Approve revision</Button>
          {!saved && <p>ForgeAI needs to save this version in the browser before you can make it current.</p>}
        </>
      )}
      {isDraft && eligible && !canApprove && (
        <p>Build a new revision from the current agent to compare these sources against its checks.</p>
      )}
    </section>}
    {showUploader && <Dialog open={open} onOpenChange={(value) => { if (!submitting) onOpenChange(value) }}>
      <DialogContent className="forge-modal source-dialog">
        <DialogHeader>
          <DialogTitle>Update sources</DialogTitle>
          <DialogDescription>Replay the earlier checks against a draft with the new documents.</DialogDescription>
        </DialogHeader>
        <RevisionSources busy={busy} submitting={submitting} onRevise={onRevise} dark={dark}
          sources={sources} upload={upload} sampleSource={sampleSource} />
      </DialogContent>
    </Dialog>}
    </>
  )
}
