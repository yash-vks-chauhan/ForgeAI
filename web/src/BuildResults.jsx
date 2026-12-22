import { useState } from 'react'
import { ArrowRight, Check, ChevronRight, CircleAlert, CircleCheck, CircleMinus, CirclePause, CircleX, Download, FileQuestionMark, MessageCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { RunProgress } from './RunProgress.jsx'
import { stopLabels } from './run-progress.js'
import { WorkspaceChoiceMenu } from './WorkspaceChoiceMenu.jsx'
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

function ResultCase({ row, section, expectation, indexedSources, loadPreview, onSources }) {
  const { label, icon: Icon } = outcomes[row.outcome]
  const condition = row.outcome === 'unscored' ? 'No verdict' : failureLabels[row.failure]
  return (
    <li id={caseTarget(section, row.case_id)} tabIndex={-1}>
      <Dialog>
        <DialogTrigger asChild>
          <button type="button" className="result-case result-case-trigger" data-outcome={row.outcome} data-check-detail>
            <span className="result-badge"><Icon aria-hidden="true" />{label}</span>
            <span className="result-case-title"><strong>{row.question || row.case_id}</strong>
              {condition && <small>{condition}</small>}
            </span>
            <ChevronRight className="result-case-chevron" aria-hidden="true" />
          </button>
        </DialogTrigger>
        <DialogContent className="workspace-reader workspace-check forge-modal">
          <DialogHeader>
            <DialogTitle>Check details</DialogTitle>
            <DialogDescription>{condition || label}</DialogDescription>
          </DialogHeader>
          <CheckDetail row={row} label={label} icon={Icon} expectation={expectation} indexedSources={indexedSources}
            loadPreview={loadPreview} onSources={onSources}
            fallback={<div className="result-case-details"><DocumentSkeleton label="Opening check details…" /></div>}
            unavailable={<div className="result-case-details" role="status">
              <h3 className="check-question-heading">{row.question || row.case_id}</h3>
              <p>{row.response?.text || 'No reply was recorded.'}</p>
              <p className="result-note">The full check details couldn’t load. They’re available in the run report.</p>
            </div>} />
        </DialogContent>
      </Dialog>
    </li>
  )
}

function RunDetails({ job, score }) {
  const { report, requirements, scorecards } = job
  const status = job.run_status ?? report?.status
  const reason = job.stop_reason ?? report?.stop_reason
  const answers = score?.answer_score
  const tools = score?.tool_score

  return (
    <section className="run-technical-details" aria-label="Run report and artifacts">
      {(status || reason || answers || tools?.total > 0) && <dl className="run-facts">
        {status && <div><dt>Run status</dt><dd>{status.replaceAll('_', ' ')}</dd></div>}
        {reason && <div><dt>Stop reason</dt><dd>{stopLabels[reason] ?? reason.replaceAll('_', ' ')}</dd></div>}
        {answers && <div><dt>Final answers</dt><dd>{answers.passed} of {answers.total} passed</dd></div>}
        {tools?.total > 0 && <div><dt>Tool behavior</dt><dd>{tools.passed} of {tools.total} passed · {tools.unscored} unscored</dd></div>}
      </dl>}
      {(requirements || scorecards || report) && <section>
        <h3 className="detail-section-heading">Run artifacts</h3>
        <RunArtifacts requirements={requirements} scorecards={scorecards} report={report}
          fallback={<DocumentSkeleton label="Opening run artifacts…" />}
          unavailable={<p role="status">The artifact preview couldn’t load.{job.can_download && ' The run ZIP contains the saved artifacts.'}</p>} />
      </section>}
    </section>
  )
}

function CheckFilters({ filters, filter, onChange }) {
  const options = filters.map(([id, label, count]) => [id, `${label} · ${count}`])
  const selected = options.find(([id]) => id === filter)[1]
  return (
    <div className="results-filter-row">
      <h3>Evaluation checks</h3>
      <div role="group" aria-label="Filter evaluation checks" className="workspace-check-filters">
        {filters.map(([id, label, count]) => <Button key={id} type="button" size="xs" variant="ghost"
          aria-pressed={filter === id} onClick={() => onChange(id)}>{label}<small>{count}</small></Button>)}
      </div>
      <WorkspaceChoiceMenu className="results-filter-menu" label={`Filter evaluation checks, ${selected}`}
        value={filter} options={options} onChange={onChange} />
    </div>
  )
}

export function BuildResults({ job, onDownload, downloading, loadPreview, onSources, onChat, onReview, nextAction, summary, onRetryInputs }) {
  const report = job.report
  const partial = report?.partial_evaluation
  const card = job.scorecards?.find((item) => item.revision === report?.selected_revision)?.scorecard
  const score = card ?? report?.score ?? partial
  const rows = card?.results ?? (report?.score ? report.remaining_failures : partial?.failures) ?? []
  const cases = rows.filter(({ outcome }) => Object.hasOwn(outcomes, outcome))
  const counts = { pass: score?.passed ?? 0, fail: score?.failed ?? 0, unscored: score?.unscored ?? 0 }
  const attention = counts.fail + counts.unscored
  const [filter, setFilter] = useState(attention ? 'attention' : 'all')
  const filters = [
    ['attention', 'Needs attention', attention],
    ['all', 'All checks', partial && !report?.score ? partial.recorded : score?.total ?? 0],
    ['pass', 'Passed', counts.pass], ['fail', 'Failed', counts.fail], ['unscored', 'Unscored', counts.unscored],
  ]
  const visible = cases.filter(({ outcome }) => filter === 'all' || filter === outcome || (filter === 'attention' && outcome !== 'pass'))
  const indexedSources = job.requirements?.sources ?? []
  const gaps = job.document_readiness?.topic_gaps ?? job.requirements?.topics?.filter(topic => topic.status === 'unsupported') ?? []
  const effective = job.revision?.effective_score
  const reviewTarget = nextAction?.target
  const showReview = reviewTarget && reviewTarget !== 'results-heading' && !(gaps.length && reviewTarget === 'readiness-heading')
  function review() {
    // Mount the target before the workspace tries to focus its case dialog.
    if (/^(replay|partial)-case-/.test(reviewTarget)) setFilter('all')
    onReview()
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

  return (
    <section className="results-page" aria-labelledby="results-heading">
      <div className="workspace-page-heading">
        <div><h2 id="results-heading" tabIndex={-1}>Build results</h2>
          <p>{score ? `${job.revision ? 'Replay of earlier checks' : 'Latest evaluation'} · ${score.total} ${score.total === 1 ? 'check' : 'checks'}` : summary}</p>
        </div>
        {(job.has_agent || job.can_download) && <div className="results-actions">
          {job.has_agent && <Button type="button" onClick={onChat}><MessageCircle aria-hidden="true" />Open test chat</Button>}
          {job.can_download && <Button className="workspace-download-zip" type="button" variant="outline" onClick={onDownload}
            disabled={downloading} aria-label={downloading ? 'Downloading…' : 'Download run ZIP'}>
            <Download aria-hidden="true" />{downloading ? 'Downloading…' : 'Download ZIP'}
          </Button>}
        </div>}
      </div>
      {score && <section className="workspace-results-summary" aria-label="Evaluation summary"><dl className="result-summary" aria-label="Evaluator verdicts">
        {Object.entries(outcomes).map(([key, { label, icon: Icon }]) => (
          <div className="result-total" key={key} data-empty={counts[key] === 0}>
            <dt><Icon aria-hidden="true" />{label}</dt><dd>{counts[key]}</dd>
          </div>
        ))}
      </dl>{score.total > 0 && <div className="workspace-result-bar" aria-hidden="true">
        {Object.keys(outcomes).filter((key) => counts[key] > 0).map((key) => <span key={key} data-outcome={key} style={{ flex: counts[key] }} />)}
      </div>}</section>}
      {!score && <div className="workspace-pane-empty">
        <span className="workspace-pane-empty-icon"><CircleCheck size={25} aria-hidden="true" /></span>
        <h3>No evaluation results yet</h3>
        <p>Once an evaluation runs, its scores and recorded replies will appear here.</p>
      </div>}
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
      {(qualityNotes.length > 0 || gaps.length > 0) && <div className="results-notices workspace-disclosure-group">
        {qualityNotes.length > 0 && <WorkspaceDisclosure className="quality-checks" icon={CircleAlert} label="Quality target unmet">
          <ul className="quality-check-details">{qualityNotes.map((note) => <li key={note}>{note}</li>)}</ul>
        </WorkspaceDisclosure>}
        {gaps.length > 0 && <div className="results-source-gap">
          <FileQuestionMark size={16} aria-hidden="true" />
          <strong>{gaps.length === 1 ? `Evidence needed · ${gaps[0].topic}` : `${gaps.length} topics need evidence`}</strong>
          <button type="button" onClick={onSources}>View sources <ArrowRight size={14} aria-hidden="true" /></button>
        </div>}
      </div>}
      {score && <>
        <CheckFilters filters={filters} filter={filter} onChange={setFilter} />
        {visible.length > 0 ? <ul key={filter} className="result-list workspace-row-list motion-enter" aria-label="Evaluation cases">
          {visible.map((row) => <ResultCase key={row.case_id} row={row} section={report?.score ? 'replay' : 'partial'}
            expectation={job.case_expectations?.[row.case_id]} indexedSources={indexedSources} loadPreview={loadPreview} onSources={onSources} />)}
        </ul> : <div key={filter} className="workspace-row-list motion-enter">
          <p className="result-empty"><Check size={18} aria-hidden="true" />{filters.find(([id]) => id === filter)?.[2] === 0
            ? emptyFilters[filter] : 'Case details are unavailable for this saved run.'}</p>
        </div>}
        {card && partial?.failures?.length > 0 && <WorkspaceDisclosure className="interrupted-checks" icon={CirclePause}
          label="Interrupted evaluation cases" meta={partial.failures.length}>
          <ul className="result-list workspace-row-list">
            {partial.failures.map((row) => <ResultCase key={row.case_id} row={row} section="partial"
              expectation={job.case_expectations?.[row.case_id]} indexedSources={indexedSources} loadPreview={loadPreview} onSources={onSources} />)}
          </ul>
        </WorkspaceDisclosure>}
      </>}
      <RunProgress job={job} compact runDetails={(job.requirements || job.scorecards || report || job.run_status || job.stop_reason)
        && <RunDetails job={job} score={score} />} />
    </section>
  )
}
