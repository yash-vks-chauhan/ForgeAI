import { useRef, useState } from 'react'
import { ArrowRight, Check, ChevronDown, ChevronLeft, ChevronRight, CircleAlert, CircleCheck, CircleMinus, CirclePause, CircleX, Download, FileQuestionMark, FileText, ListChecks, MessageCircle, PanelsTopLeft } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { WorkspaceChoiceMenu } from './WorkspaceChoiceMenu.jsx'
import { MissingTopics } from './DocumentReadiness.jsx'
import { RawEvents } from './RawEvents.jsx'
import { DetailHeading, useSheetResize, WorkspaceDetailPanel } from './WorkspaceDetailPanel.jsx'
import { agentIdentity } from './agent-identity.js'
import { runPresentation, stopLabels } from './run-progress.js'
import { WorkspaceDisclosure } from './WorkspaceDisclosure.jsx'
import { caseTarget } from './run-next-action.js'
import { DocumentSkeleton } from './LoadingSkeleton.jsx'
import { deferView } from './deferred-view.jsx'

const CheckDetail = deferView(() => import('./CheckDetail.jsx').then(module => module.CheckDetail))
const RunArtifacts = deferView(() => import('./RunArtifacts.jsx').then(module => module.RunArtifacts))

const outcomes = {
  pass: { label: 'Passed', icon: CircleCheck },
  fail: { label: 'Failed', icon: CircleX },
  unscored: { label: 'Unscored', icon: CircleMinus },
}

const failureLabels = {
  retrieval_miss: 'Missing evidence',
  prompt_defect: 'Instruction mismatch',
  hallucination: 'Unsupported answer',
  wrong_refusal: 'Incorrect refusal',
  tool_defect: 'Tool check failed',
}

const emptyFilters = {
  attention: 'No checks need attention.',
  fail: 'No checks failed.',
  unscored: 'No checks are unscored.',
  pass: 'No checks passed.',
  all: 'No checks were recorded.',
}

function evaluation(job) {
  const report = job.report
  const partial = report?.partial_evaluation
  const card = job.scorecards?.find(item => item.revision === report?.selected_revision)?.scorecard
  const score = card ?? report?.score ?? partial
  const rows = card?.results ?? (report?.score ? report.remaining_failures : partial?.failures) ?? []
  return { score, partial, card, cases: rows.filter(row => Object.hasOwn(outcomes, row.outcome)) }
}

function caseDescription(row) {
  if (row.outcome === 'unscored') return 'Unscored'
  if (row.outcome === 'fail') return failureLabels[row.failure] || 'Failed'
  if (row.response?.status === 'refuse') return 'Correctly declined'
  if (row.response?.status === 'clarify') return 'Asked for clarification'
  return row.response?.citations?.length ? 'Answered with a source' : 'Passed'
}

function ResultCase({ row, section, onOpen }) {
  const Icon = row.outcome !== 'pass' ? outcomes[row.outcome].icon
    : row.response?.status === 'refuse' ? FileQuestionMark : MessageCircle
  return <li id={caseTarget(section, row.case_id)} tabIndex={-1}>
    <button type="button" className="detail-row result-case-trigger" data-check-detail data-outcome={row.outcome}
      aria-haspopup="dialog" onClick={event => onOpen(row, section, event.currentTarget)}>
      <span className="detail-row-icon"><Icon size={19} aria-hidden="true" /></span>
      <span className="detail-row-copy"><strong>{row.question || row.case_id}</strong>
        <small>{caseDescription(row)}</small>
      </span>
      <ChevronRight aria-hidden="true" size={16} />
    </button>
  </li>
}

function CheckBrowser({ job, cases, initialCase, loadPreview, onSources }) {
  const [selected, setSelected] = useState(initialCase)
  const resize = useSheetResize()
  const index = Math.max(0, cases.findIndex(row => row.case_id === selected))
  const row = cases[index]
  function move(event, offset) {
    resize(event.currentTarget)
    event.currentTarget.closest('.detail-contents').scrollTop = 0
    setSelected(cases[(index + offset + cases.length) % cases.length].case_id)
  }
  return <>
    <div className="check-navigator">
      <span aria-live="polite">Check {index + 1} of {cases.length}</span>
      {cases.length > 1 && <>
        <Button type="button" size="icon-sm" variant="outline" aria-label="Previous check"
          onClick={event => move(event, -1)}><ChevronLeft /></Button>
        <Button type="button" size="icon-sm" variant="outline" aria-label="Next check"
          onClick={event => move(event, 1)}><ChevronRight /></Button>
      </>}
    </div>
    <CheckDetail key={row.case_id} row={row} {...outcomes[row.outcome]} expectation={job.case_expectations?.[row.case_id]}
      indexedSources={job.requirements?.sources ?? []} loadPreview={loadPreview} onSources={onSources}
      fallback={<DocumentSkeleton label="Opening check details…" />}
      unavailable={<div role="status">
        <h3>{row.question || row.case_id}</h3>
        <p>{row.response?.text || 'No reply was recorded.'}</p>
        <p>The full check details couldn’t load. They’re available in the run report.</p>
      </div>} />
  </>
}

function RunOverview({ job, title, versionNumber, score, cases }) {
  const status = job.run_status ?? job.report?.status ?? job.status
  const reason = job.stop_reason ?? job.report?.stop_reason
  const answers = score?.answer_score
  const tools = score?.tool_score
  const view = runPresentation(job, null, Boolean(job.revision))
  const heading = view.status === 'ready' ? 'Build complete' : view.status === 'stopped' ? 'Build stopped' : 'Build progress'
  const agent = agentIdentity(title).title
  const caption = [agent, versionNumber && 'Version ' + versionNumber].filter(Boolean).join(' · ')
  const responses = [['answer', 'answered'], ['refuse', 'declined'], ['clarify', 'clarified']]
    .map(([key, label]) => [cases.filter(row => row.response?.status === key).length, label])
    .filter(([count]) => count > 0).map(([count, label]) => count + ' ' + label).join(' · ')
  return <>
    <DetailHeading title={heading} caption={caption} results />
    <dl className="detail-pairs">
      {status && <div><dt>Run status</dt><dd>{status.replaceAll('_', ' ')}</dd></div>}
      {reason && <div><dt>Stop reason</dt><dd>{stopLabels[reason] ?? reason.replaceAll('_', ' ')}</dd></div>}
      {score && <div><dt>Evaluation</dt><dd>{score.passed} of {score.total} checks passed</dd></div>}
      {responses && cases.length === score?.total && <div><dt>Responses</dt><dd>{responses}</dd></div>}
      {answers && <div><dt>Final answers</dt><dd>{answers.passed} of {answers.total} passed</dd></div>}
      {tools?.total > 0 && <div><dt>Tool behavior</dt><dd>{tools.passed} of {tools.total} passed · {tools.unscored} unscored</dd></div>}
    </dl>
    <h4>Progress log</h4>
    <ol className="detail-progress">
      {view.milestones.slice().reverse().map((entry, i) => <li key={entry.key + i}>
        {entry.done ? <Check size={15} aria-hidden="true" /> : <span aria-hidden="true" />}
        <div>{entry.label}{entry.detail && <small>{entry.detail}</small>}</div>
      </li>)}
    </ol>
    <RawEvents events={job.events ?? []} />
  </>
}

export function RunDetails({ job, title, versionNumber, loadPreview, onSources, onDownload, downloading,
  trigger, open, onOpenChange, selection, returnFocus }) {
  const { score, cases, card, partial } = evaluation(job)
  const currentChecks = selection?.section === 'partial' && card && partial?.failures?.length ? partial.failures : cases
  const files = [['Requirements', job.requirements], ['Scorecards', job.scorecards], ['Run report', job.report]]
    .filter(([, value]) => value != null)
  const sections = [
    { id: 'overview', icon: PanelsTopLeft, label: 'Overview', content:
      <RunOverview job={job} title={title} versionNumber={versionNumber} score={score} cases={cases} /> },
    ...(currentChecks.length ? [{
      id: 'checks', label: 'Evaluation checks', icon: ListChecks, hideMobileAction: true,
      content: <CheckBrowser job={job} cases={currentChecks} initialCase={selection?.id}
        loadPreview={loadPreview} onSources={onSources} />,
    }] : []),
    ...files.map(([label, value], i) => ({
      id: label, label, icon: FileText, group: i === 0 ? 'Run files' : null,
      content: <RunArtifacts label={label} value={value} versionNumber={versionNumber}
        fallback={<DocumentSkeleton label="Opening run artifacts…" />}
        unavailable={<p role="status">The artifact preview couldn’t load.{job.can_download && ' The run ZIP contains the saved artifacts.'}</p>} />,
    })),
  ]
  const download = job.can_download && onDownload && <Button type="button" variant="outline" onClick={onDownload}
    disabled={downloading} aria-label={downloading ? 'Downloading…' : 'Download run ZIP'}>
    <Download aria-hidden="true" />{downloading ? 'Downloading…' : 'Download ZIP'}
  </Button>
  return <WorkspaceDetailPanel title={selection?.id ? 'Check details' : 'Technical details'}
    description="Build status, evaluation checks, run files and progress events."
    trigger={trigger} sections={sections} initialId={selection?.id ? 'checks' : 'overview'}
    action={download} open={open} onOpenChange={onOpenChange} returnFocus={returnFocus} />
}

function CheckFilters({ filters, filter, onChange }) {
  const [, label, count] = filters.find(([id]) => id === filter)
  return <WorkspaceChoiceMenu label="Filter evaluation checks" value={filter} options={filters}
    onChange={onChange} className="check-filter">
    {filter === 'all' ? 'Evaluation checks' : label + ' · ' + count}
  </WorkspaceChoiceMenu>
}

export function BuildResults({ job, title, versionNumber, onDownload, downloading, loadPreview, onSources, onChat,
  onReview, nextAction, summary, onRetryInputs }) {
  const report = job.report
  const { card, score, partial, cases } = evaluation(job)
  const attention = (score?.failed ?? 0) + (score?.unscored ?? 0)
  const [filter, setFilter] = useState(attention ? 'attention' : 'all')
  const [expanded, setExpanded] = useState(false)
  const [selection, setSelection] = useState(null)
  const returnFocus = useRef(null)
  const matches = {
    all: () => true,
    attention: row => row.outcome !== 'pass',
    answered: row => row.response?.status === 'answer',
    declined: row => row.response?.status === 'refuse',
    clarified: row => row.response?.status === 'clarify',
  }
  const visible = cases.filter(matches[filter] || (row => row.outcome === filter))
  const statuses = [['answered', 'Answered'], ['declined', 'Declined'], ['clarified', 'Clarified']]
    .map(([id, text]) => [id, text, cases.filter(matches[id]).length]).filter(([, , count]) => count)
  const filters = [
    ['all', 'All checks', partial && !report?.score ? partial.recorded : score?.total ?? 0],
    ...statuses, ['attention', 'Needs attention', attention],
    ['pass', 'Passed', score?.passed ?? 0], ['fail', 'Failed', score?.failed ?? 0], ['unscored', 'Unscored', score?.unscored ?? 0],
  ]
  const gaps = job.document_readiness?.topic_gaps ?? job.requirements?.topics?.filter(topic => topic.status === 'unsupported') ?? []
  const effective = job.revision?.effective_score
  const reviewTarget = nextAction?.target
  const showReview = reviewTarget && reviewTarget !== 'results-heading' && !(gaps.length && reviewTarget === 'readiness-heading')
  function review() {
    if (/^(replay|partial)-case-/.test(reviewTarget)) {
      setFilter('all')
      setExpanded(true)
    }
    onReview()
  }
  function openCheck(row, section, trigger) {
    returnFocus.current = trigger
    setSelection({ open: true, id: row.case_id, section })
  }
  const quality = report?.score
  const target = report?.quality_target
  const qualityNotes = quality?.quality_pass === false ? [
    Number.isFinite(target) && quality.score < target && quality.total > 0
      && `At least ${Math.ceil(target * quality.total)} of ${quality.total} cases must pass.`,
    quality.refusal_passed < quality.refusal_total && `${quality.refusal_passed} of ${quality.refusal_total} refusal cases passed. All must pass.`,
    quality.unsupported_claims > 0 && `${quality.unsupported_claims} unsupported claims recorded.`,
    quality.unscored > 0 && 'Every case needs a score.',
    quality.tool_score?.passed < quality.tool_score?.total && `${quality.tool_score.passed} of ${quality.tool_score.total} required tool checks passed.`,
  ].filter(Boolean) : []

  const passed = score?.passed === score?.total && score?.total > 0
  const caption = score ? score.passed + ' of ' + score.total + (score.total === 1 ? ' check passed' : ' checks passed') : summary
  return <section className="results-page workspace-insights" aria-labelledby="results-heading">
    <DetailHeading id="results-heading" title="Build results" results caption={caption}
      statusIcon={passed ? CircleCheck : CircleAlert}
      action={job.has_agent && <Button type="button" onClick={onChat}><MessageCircle aria-hidden="true" />Open chat</Button>} />
    {(job.revision || partial || report?.error || onRetryInputs) && (
      <div className="results-context">
        <div><p>{summary}</p>
          {effective && <p>{effective.passed}/{effective.total} current checks passed.</p>}
          {partial && <p>{partial.recorded} of {partial.total} recorded in the interrupted pass · {partial.remaining} remaining.</p>}
          {report?.error && <p role="alert">{report.error}</p>}
        </div>
        {showReview && <Button type="button" size="sm" variant="outline" onClick={review}>{nextAction.label}</Button>}
        {onRetryInputs && <Button type="button" size="sm" variant="outline" onClick={onRetryInputs}>Edit original inputs</Button>}
      </div>
    )}
    {qualityNotes.length > 0 && <WorkspaceDisclosure className="quality-checks" icon={CircleAlert} label="Quality target unmet">
      <ul className="quality-check-details">{qualityNotes.map(note => <li key={note}>{note}</li>)}</ul>
    </WorkspaceDisclosure>}
    <div className="detail-list-heading">
      <h3>{score ? <CheckFilters filters={filters} filter={filter} onChange={id => { setFilter(id); setExpanded(false) }} />
        : 'Evaluation checks'}</h3>
      <button type="button" className="detail-link" aria-haspopup="dialog" onClick={event => {
        returnFocus.current = event.currentTarget
        setSelection({ open: true })
      }}>Technical details <ChevronRight size={14} aria-hidden="true" /></button>
    </div>
    {!score ? <div className="workspace-pane-empty">
      <h3>No evaluation results yet</h3>
      <p>Once an evaluation runs, its scores and recorded replies will appear here.</p>
    </div> : <>
      {visible.length ? <ul key={filter} className="workspace-row-list" aria-label="Evaluation cases">
        {visible.slice(0, expanded ? visible.length : 3).map(row => <ResultCase key={row.case_id} row={row}
          section={report?.score ? 'replay' : 'partial'} onOpen={openCheck} />)}
      </ul> : <p className="result-empty" role="status">
        {filters.find(([id]) => id === filter)?.[2] === 0 ? emptyFilters[filter] : 'Case details are unavailable for this saved run.'}
      </p>}
      {visible.length > 3 && <button className="detail-link detail-see-all" type="button" aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}>{expanded ? 'Show fewer checks' : 'Show all ' + visible.length + ' checks'}
        <ChevronDown size={14} aria-hidden="true" />
      </button>}
      {card && partial?.failures?.length > 0 && <WorkspaceDisclosure className="interrupted-checks" icon={CirclePause}
        label="Interrupted evaluation cases" meta={partial.failures.length}>
        <ul className="workspace-row-list">
          {partial.failures.map(row => <ResultCase key={row.case_id} row={row} section="partial" onOpen={openCheck} />)}
        </ul>
      </WorkspaceDisclosure>}
    </>}
    <MissingTopics gaps={gaps}>
      <Button type="button" variant="outline" size="sm" onClick={onSources}>View sources <ArrowRight aria-hidden="true" /></Button>
    </MissingTopics>
    <RunDetails job={job} title={title} versionNumber={versionNumber} onDownload={onDownload} downloading={downloading}
      loadPreview={loadPreview} onSources={onSources} selection={selection} returnFocus={returnFocus}
      open={Boolean(selection?.open)} onOpenChange={open => setSelection(current => ({ ...current, open }))} />
  </section>
}
