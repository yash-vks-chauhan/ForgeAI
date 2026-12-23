const STAGES = ['Inspect sources', 'Build agent', 'Test responses', 'Prepare results']
const SCORED = /^Scored (\d+) of (\d+) cases \((.+)\)$/
const FINISHED = /^Run finished \((quality_target|iteration_limit|no_targeted_repair|no_improvement|regression_evaluated)\)$/
const REVISION_EVENT = /^(Revised sources accepted\.|Frozen replay finished|Checking changed source evidence|Checked revised evidence for |Source revision review finished)/

function passName(label, isRevision) {
  if (label === 'baseline') return isRevision ? 'Previous evaluation' : 'Baseline'
  if (label === 'tournament') return 'Second candidate'
  const repair = /^repair-(\d+)$/.exec(label)
  return repair ? `Repair ${repair[1]}` : 'Current test pass'
}

function readEvent(event, isRevision) {
  const scored = SCORED.exec(event)
  if (scored) {
    const [, done, total, label] = scored
    const pass = passName(label, isRevision)
    const checked = Number(done)
    const checks = Number(total)
    const count = checks > 0 && Number.isSafeInteger(checks) && checked <= checks
      ? { checked, total: checks, pass } : null
    return { stage: 2, detail: count ? '' : 'Checking responses in this pass.', count }
  }
  if (event.startsWith('Evaluating ')) {
    const pass = passName(event.slice('Evaluating '.length), isRevision)
    return { stage: 2, detail: `${pass} testing started.` }
  }
  if (/^(Frozen replay finished|Checking changed source evidence|Checked revised evidence for )/.test(event)) {
    return { stage: 2, detail: 'Checking the revision against earlier results and changed sources.' }
  }
  if (event === 'Generating an alternate prompt for the tournament') {
    return { stage: 2, detail: 'Preparing a second candidate for the same test cases.' }
  }
  if (/^(Generating and verifying the frozen evaluation suite|Reusing a generated evaluation suite|Validated \d+ cases)/.test(event)) {
    return { stage: 2, detail: 'Preparing verified test cases for your agent.' }
  }
  if (event === 'Checking suggested questions against the selected agent') {
    return { stage: 3, detail: 'Verifying suggested questions for the chat.' }
  }
  if (FINISHED.test(event) || event === 'Source revision review finished') {
    return { stage: 3, detail: 'Preparing the results.' }
  }
  if (event === 'Generating the initial agent') {
    return { stage: 1, detail: 'Creating agent instructions from your brief and sources.' }
  }
  if (event.startsWith('Document checks available.')) {
    return { stage: 0, detail: 'Checking which parts of your brief the supplied sources cover.' }
  }
  if (event === 'Waiting for requirements approval') {
    return { stage: 0, detail: 'Waiting for the requirements review.' }
  }
  if (/^(Inspecting documents|Inputs accepted\.|Revised sources accepted\.)$/.test(event)) {
    return { stage: 0, detail: 'Inspecting your source files.' }
  }
  return null
}

function partialCount(partial, isRevision) {
  if (!partial || !Number.isSafeInteger(partial.total) || !Number.isSafeInteger(partial.recorded) ||
      partial.total < 1 || partial.recorded < 0 || partial.recorded > partial.total) return null
  return { checked: partial.recorded, total: partial.total, pass: passName(partial.revision, isRevision) }
}

export function buildProgress(job, pollError, revision = false) {
  const events = job.events ?? []
  const isRevision = revision || Boolean(job.revision) || events.some((event) => REVISION_EVENT.test(event))
  const latest = events.reduceRight((progress, event) => progress ?? readEvent(event, isRevision), null)
  const runStatus = job.run_status ?? job.revision?.status ?? job.report?.status
  const partial = job.report?.partial_evaluation
  let stage = latest?.stage ?? 0
  let count = latest?.count ?? null
  let detail = latest?.detail ?? 'Waiting for the source checks to begin.'
  let state = 'running'
  let message = 'Build in progress'

  if (job.status === 'failed') {
    state = 'stopped'
    message = 'The build stopped'
    detail = job.error || 'The server could not finish the build.'
  } else if (job.status === 'completed') {
    if (runStatus === 'insufficient_evidence') {
      state = 'stopped'
      stage = 0
      count = null
      message = 'More source evidence is needed'
      detail = 'Review the source checks to see what to add.'
    } else if (runStatus === 'incomplete' || runStatus === 'cancelled' || partial || job.report?.error) {
      state = 'stopped'
      const stopReason = job.stop_reason ?? job.report?.stop_reason
      const incompleteRevisionReview = job.revision?.status === 'incomplete' && job.report?.status === 'completed'
      if (partial || stopReason === 'eval_generation_incomplete' || incompleteRevisionReview) stage = 2
      count = partialCount(partial, isRevision) ?? count
      message = runStatus === 'cancelled' ? 'Build cancelled' : 'Build ended early'
      detail = job.report?.error || job.revision?.approval_blockers?.[0] ||
        'Review the results for any checks that could be saved.'
    } else {
      state = 'complete'
      count = null
      message = isRevision ? 'Revision results are available' : 'Build results are available'
      detail = ''
    }
  } else if (pollError) {
    message = 'Connection interrupted. Retrying…'
    detail = pollError
  }

  return {
    message,
    isRevision,
    state,
    detail,
    count: stage === 2 ? count : null,
    steps: STAGES.map((label, index) => ({
      label: isRevision && index === 1 ? 'Build revision' : label,
      state: state === 'complete' || index < stage ? 'complete'
        : index > stage ? 'pending' : state === 'stopped' ? 'stopped' : 'current',
    })),
  }
}

export const stopLabels = {
  quality_target: 'Quality target met',
  no_improvement: 'Best available candidate selected',
  no_targeted_repair: 'No targeted repair available',
  iteration_limit: 'Review limit reached',
  regression_evaluated: 'Earlier checks replayed',
  insufficient_evidence: 'Source coverage check finished',
  eval_generation_incomplete: 'Case preparation ended early',
  seconds_budget: 'Time limit reached',
  token_budget: 'Model usage limit reached',
  cancelled: 'Run cancelled',
}

function milestone(event, isRevision) {
  const step = readEvent(event, isRevision)
  if (step?.count || event.startsWith('Evaluating ')) {
    const pass = step?.count?.pass ?? passName(event.slice('Evaluating '.length), isRevision)
    const { checked, total } = step?.count ?? {}
    return { key: pass, pass, label: pass === 'Baseline' ? 'Baseline evaluation' : pass,
      detail: total ? `${checked} of ${total} cases scored` : 'Scoring responses against the test cases.',
      done: total !== undefined && checked === total }
  }
  const finished = /^(Run|Frozen replay) finished \((.+)\)$/.exec(event)
  if (finished) return { key: 'evaluation-end', label: finished[1] === 'Run' ? 'Evaluation finished' : 'Replay finished',
    detail: stopLabels[finished[2]] ?? finished[2].replaceAll('_', ' '), done: true }
  if (/^(Inputs|Revised sources) accepted\.$/.test(event)) {
    return { key: 'accepted', label: 'Files received', detail: isRevision ? 'Updated files were accepted.' : 'Your brief and source files were accepted.', done: true }
  }
  const prepared = /^Validated (\d+) cases \((.+)\)$/.exec(event)
  if (prepared) return { key: 'cases', verified: Number(prepared[1]), label: 'Preparing test cases',
    detail: `${prepared[1]} test ${prepared[1] === '1' ? 'case' : 'cases'} verified.` }
  if (event.startsWith('Document checks available.')) return { key: 'coverage', label: 'Checking source coverage', detail: step.detail }
  if (event.startsWith('Checked revised evidence for ')) return { key: 'revision-evidence', label: 'Checked revised evidence', detail: event.slice('Checked revised evidence for '.length), done: true }
  const labels = {
    'Inspecting documents': ['inspect', 'Reading source files'],
    'Waiting for requirements approval': ['approval', 'Requirements review'],
    'Generating the initial agent': ['instructions', 'Drafting instructions'],
    'Generating and verifying the frozen evaluation suite': ['cases', 'Preparing test cases'],
    'Checking changed source evidence': ['revision-evidence', 'Checking revised evidence'],
    'Generating an alternate prompt for the tournament': ['candidate', 'Preparing second candidate'],
    'Source revision review finished': ['reviewed', 'Source revision reviewed'],
    'Checking suggested questions against the selected agent': ['suggestions', 'Verifying suggested questions'],
  }
  const [key, label] = labels[event] ?? (event.startsWith('Reusing a generated evaluation suite')
    ? ['cases', 'Reusing verified test cases'] : [event, 'Run update'])
  return { key, label, detail: step?.detail || event, done: key === 'reviewed' }
}

export function buildLog(events, isRevision) {
  const entries = []
  for (const event of events) {
    const item = milestone(event, isRevision)
    if (entries.at(-1)?.key === item.key) entries[entries.length - 1] = item
    else entries.push(item)
  }
  return entries
}

export function runPresentation(job, error, revision) {
  const progress = buildProgress(job, error, revision)
  const { isRevision, state, detail, count, steps } = progress
  const stage = steps.findIndex(step => step.state !== 'complete')
  const reconnecting = state === 'running' && Boolean(error)
  const status = reconnecting ? 'reconnecting' : state === 'complete' ? 'ready' : state
  const headings = ['Reading your sources', isRevision ? 'Preparing your revision' : 'Writing instructions', 'Testing responses', 'Preparing results']
  let heading = headings[stage]
  let description = detail
  let readyLabel = 'Results ready'
  if (reconnecting) {
    heading = 'Waiting for an update'
    description = `Last confirmed stage · ${headings[stage]}.`
  } else if (status === 'stopped') {
    heading = progress.message
    const reason = stopLabels[job.stop_reason ?? job.report?.stop_reason]
    if (reason && count) description = `${reason}. ${count.checked} of ${count.total} cases were recorded in this pass.`
  } else if (status === 'ready') {
    heading = isRevision ? 'Revision ready to review' : job.has_agent ? 'Your agent is ready' : progress.message
    const score = job.revision?.effective_score ?? job.report?.score
    const scored = Number.isInteger(score?.passed) && Number.isInteger(score.total) && score.total > 0
    if (scored && score.passed === score.total && score.quality_pass !== false && job.has_agent && !isRevision) {
      readyLabel = 'All checks passed'
      const checks = score.total === 1 ? '1 check' : `All ${score.total} checks`
      description = `${checks} passed. Review the results or try a question.`
    } else {
      description = scored ? `${score.passed} of ${score.total} checks passed. Review the results to see how each check was scored.`
        : 'The build results are available for review.'
    }
  } else if (count) {
    description = 'ForgeAI is checking the agent’s responses against your sources and requirements.'
  }
  const entries = buildLog(job.events ?? [], isRevision)
  const scoringStarted = entries.some(entry => entry.pass)
  for (const entry of entries) {
    if (entry.key === 'cases' && scoringStarted) {
      entry.label = 'Test cases prepared'
      entry.done = true
      if (entry.verified == null) entry.detail = 'The evaluation is using the verified test cases.'
    } else if (entry.key === 'instructions' && (stage >= 2 || status === 'ready')) {
      Object.assign(entry, { label: 'Agent instructions drafted', detail: 'Created from your brief and source files.', done: true })
    } else if (entry.key === 'coverage' && job.document_readiness?.coverage_reviewed) {
      const n = job.document_readiness.usable_files
      Object.assign(entry, { label: 'Source coverage reviewed', detail: Number.isInteger(n)
        ? `${n} ${n === 1 ? 'file is' : 'files are'} available to the agent.` : 'See the source readiness report.', done: true })
    } else if (entry.key === 'inspect' && job.document_readiness) {
      Object.assign(entry, { label: 'Sources inspected', detail: 'File checks are available in Source readiness.', done: true })
    } else if (entry.key === 'suggestions' && status === 'ready') {
      // The optional question review can finish without saving any suggestions.
      const saved = job.suggested_questions?.length
      entry.label = saved ? 'Suggested questions verified' : 'Question review finished'
      entry.detail = saved ? 'Suggestions are available in chat.' : ''
      entry.done = true
    }
  }
  if (status === 'ready' || status === 'stopped') {
    entries.push({ key: 'outcome', label: status === 'ready' ? readyLabel : stopLabels[job.stop_reason ?? job.report?.stop_reason ?? job.run_status] ?? 'Build stopped', detail: description, done: status === 'ready' })
  }
  if (!entries.length) entries.push({ key: 'waiting', label: 'Waiting for the first update', detail: 'The build has been accepted.' })
  return { ...progress, stage, status, heading, description, milestones: entries.slice(-3).reverse() }
}

// Anchor the display between polls. Whole-second server readings can arrive mid-second.
export function runClockOrigin(previous, elapsed, receivedAt) {
  const estimate = receivedAt - (Number.isFinite(elapsed) ? Math.max(0, elapsed) : 0) * 1000
  return previous == null ? estimate : Math.min(previous, estimate)
}

export function formatRunTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return '—'
  const elapsed = Math.floor(seconds)
  return [Math.floor(elapsed / 60), elapsed % 60].map(value => String(value).padStart(2, '0')).join(':')
}
