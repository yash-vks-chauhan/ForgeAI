import { useState } from 'react'
import { ArrowRight, Check, ChevronDown, ChevronRight, CircleAlert, CircleCheck, CircleMinus, CircleX, Download, FileText } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { SourceReader } from './IndexedPreview.jsx'
import { RunProgress } from './RunProgress.jsx'
import { caseTarget } from './run-next-action.js'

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

const nextSteps = {
  retrieval_miss: 'Check that the source contains the required passage, then update the sources and replay this case.',
  prompt_defect: 'Review the expected behavior and the recorded reply. Test the question again after updating the brief.',
  hallucination: 'Compare the reply with the quoted source. Verify the missing evidence before using this answer.',
  wrong_refusal: 'Check the scope and refusal rules in the brief, then test the question again.',
  tool_defect: 'Review the recorded tool checks and verify the catalogue row or calculation inputs.',
}

function JsonDetails({ label, value }) {
  if (value == null) return null
  return <details><summary>{label}</summary><pre>{JSON.stringify(value, null, 2)}</pre></details>
}

function ResultCase({ row, section, expectation, indexedSources, loadPreview, onSources }) {
  const { label, icon: Icon } = outcomes[row.outcome]
  const condition = row.outcome === 'unscored' ? 'No verdict' : failureLabels[row.failure]
  const evidence = row.trace?.evidence ?? []
  const cited = new Set(row.response?.citations ?? [])
  const sources = evidence.filter((source) => cited.has(source.chunk_id))
  const expected = { answer: 'Answer from the supplied sources', refuse: 'Refuse the request', clarify: 'Ask a clarifying question' }
  const step = nextSteps[row.failure] ?? (row.outcome === 'unscored'
    ? 'Replay the check to obtain a verdict.' : 'Review the expected behavior and the recorded reply before replaying this case.')
  const toolChecks = row.tool_behavior?.checks?.filter((check) => !check.passed) ?? []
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
        <div className="result-case-details">
          <span className="result-badge"><Icon size={13} aria-hidden="true" />{label}</span>
          <h3 className="check-question-heading">{row.question || row.case_id}</h3>
          <dl className="result-comparison">
            <div><dt>Expected behavior</dt><dd>{expectation ?? expected[row.expected_status] ?? 'See the run report'}</dd></div>
            <div><dt>Recorded reply</dt><dd>{row.response?.text || 'No reply was recorded.'}</dd></div>
          </dl>
          {row.reason && <p className="result-note">{row.reason}</p>}
          {row.outcome !== 'pass' && <section className="result-next-step"><h4>Next step</h4><p>{step}</p></section>}
          {toolChecks.length > 0 && <ul className="detail-list">{toolChecks.map((check, index) => <li key={index}>{check.detail}</li>)}</ul>}
          {sources.length > 0 && <div className="result-evidence">
            <h4 className="small-heading">Source excerpts</h4>
            {sources.map((source) => {
              const indexed = indexedSources.find(({ path }) => path === source.source_path)
              return <div className="evidence-area" key={source.chunk_id}>
                <p className="evidence-file"><FileText size={13} aria-hidden="true" /><strong>{source.source_path}</strong><small>{source.locator}</small></p>
                <blockquote className="evidence-copy">{source.text}</blockquote>
                {indexed?.id && <SourceReader source={indexed} load={loadPreview} backLabel="Back to check"
                  citation={{ locator: source.locator, excerpt: source.text }}>
                  <Button type="button" variant="ghost" size="xs">View source</Button>
                </SourceReader>}
              </div>
            })}
          </div>}
          {row.failure === 'retrieval_miss' && <DialogClose asChild>
            <Button type="button" size="sm" onClick={onSources}>Review source coverage <ArrowRight aria-hidden="true" /></Button>
          </DialogClose>}
        </div>
        </DialogContent>
      </Dialog>
    </li>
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
  const gaps = job.document_readiness?.topic_gaps ?? []
  const effective = job.revision?.effective_score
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
        {job.can_download && <Button className="workspace-download-zip" type="button" variant="outline" size="sm" onClick={onDownload}
          disabled={downloading} aria-label={downloading ? 'Downloading…' : 'Download run ZIP'}>
          <Download aria-hidden="true" />{downloading ? 'Downloading…' : 'Download ZIP'}
        </Button>}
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
      {(job.revision || partial || report?.error) && (
        <div className="results-context">
          <div><p>{summary}</p>
            {effective && <p>{effective.passed}/{effective.total} current checks passed.</p>}
            {partial && <p>{partial.recorded} of {partial.total} recorded in the interrupted pass · {partial.remaining} remaining.</p>}
            {report?.error && <p role="alert">{report.error}</p>}
          </div>
          {nextAction?.target && <Button type="button" size="sm" variant="outline" onClick={onReview}>{nextAction.label}</Button>}
        </div>
      )}
      {score && <>
        <div className="results-filter-row">
          <h3>Evaluation checks</h3>
          <div role="group" aria-label="Filter evaluation checks" className="workspace-check-filters">
            {filters.map(([id, label, count]) => <Button key={id} type="button" size="xs" variant="ghost"
              aria-pressed={filter === id} onClick={() => setFilter(id)}>{label}<small>{count}</small></Button>)}
          </div>
        </div>
        {visible.length > 0 ? <ul className="result-list workspace-row-list" aria-label="Evaluation cases">
          {visible.map((row) => <ResultCase key={row.case_id} row={row} section={report?.score ? 'replay' : 'partial'}
            expectation={job.case_expectations?.[row.case_id]} indexedSources={indexedSources} loadPreview={loadPreview} onSources={onSources} />)}
        </ul> : <div className="workspace-row-list">
          <p className="result-empty"><Check size={18} aria-hidden="true" />{filters.find(([id]) => id === filter)?.[2] === 0
            ? emptyFilters[filter] : 'Case details are unavailable for this saved run.'}</p>
        </div>}
        {card && partial && partial.failures.length > 0 && <details className="run-technical-details">
          <summary>Interrupted evaluation cases</summary>
          <ul className="result-list workspace-row-list">
            {partial.failures.map((row) => <ResultCase key={row.case_id} row={row} section="partial"
              expectation={job.case_expectations?.[row.case_id]} indexedSources={indexedSources} loadPreview={loadPreview} onSources={onSources} />)}
          </ul>
        </details>}
      </>}
      {qualityNotes.length > 0 && <details className="quality-checks">
        <summary>
          <CircleAlert size={15} aria-hidden="true" /><strong>Quality target unmet</strong>
          <ChevronDown size={14} aria-hidden="true" />
        </summary>
        <ul className="quality-check-details">{qualityNotes.map((note) => <li key={note}>{note}</li>)}</ul>
      </details>}
      {gaps.length > 0 && <div className="results-context results-source-gap">
        <div><p>Source coverage needs review</p><p>{gaps[0].evidence_requested || gaps[0].topic}</p></div>
        <Button type="button" size="sm" variant="outline" onClick={onSources}>View sources</Button>
      </div>}
      <div className="workspace-actions">
        {job.has_agent && <Button type="button" size="sm" onClick={onChat}>Open test chat</Button>}
        {onRetryInputs && <Button type="button" size="sm" variant="outline" onClick={onRetryInputs}>Edit original inputs</Button>}
      </div>
      <RunProgress job={job} compact runDetails={(job.requirements || job.scorecards || report || job.run_status || job.stop_reason) && (
        <section className="run-technical-details" aria-label="Run report and artifacts">
          {score?.answer_score && <p>Final answers: {score.answer_score.passed}/{score.answer_score.total} passed</p>}
          {score?.tool_score?.total > 0 && <p>Tool behavior: {score.tool_score.passed}/{score.tool_score.total} passed · {score.tool_score.unscored} unscored</p>}
          {job.run_status && <p>Run status {job.run_status.replaceAll('_', ' ')}</p>}
          {job.stop_reason && <p>Stop reason {job.stop_reason.replaceAll('_', ' ')}</p>}
          <JsonDetails label="Requirements" value={job.requirements} />
          <JsonDetails label="Scorecards" value={job.scorecards} />
          <JsonDetails label="Run report" value={report} />
        </section>
      )} />
    </section>
  )
}
