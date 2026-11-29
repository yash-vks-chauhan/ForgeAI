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

export function buildProgress(job, pollError) {
  const events = job.events ?? []
  const isRevision = Boolean(job.revision) || events.some((event) => REVISION_EVENT.test(event))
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

const stopLabels = {
  quality_target: 'Quality target met',
  no_improvement: 'Best available candidate selected',
  no_targeted_repair: 'No targeted repair available',
  iteration_limit: 'Review limit reached',
  regression_evaluated: 'Earlier checks replayed',
  eval_generation_incomplete: 'Case preparation ended early',
  seconds_budget: 'Time limit reached',
  token_budget: 'Model usage limit reached',
  cancelled: 'Run cancelled',
}

export function buildLog(events, isRevision) {
  const entries = []
  for (const event of events) {
    const step = readEvent(event, isRevision)
    if (step?.count) {
      const { pass, total, checked } = step.count
      const item = { pass, label: pass, detail: `${checked} of ${total} cases scored` }
      if (entries.at(-1)?.pass === pass) entries[entries.length - 1] = item
      else entries.push(item)
      continue
    }
    const finished = /^(Run|Frozen replay) finished \((.+)\)$/.exec(event)
    if (finished) {
      entries.push({
        label: finished[1] === 'Run' ? 'Evaluation finished' : 'Replay finished',
        detail: stopLabels[finished[2]] ?? finished[2].replaceAll('_', ' '),
      })
      continue
    }
    const prepared = /^Validated (\d+) cases \((.+)\)$/.exec(event)
    if (prepared) {
      const count = { key: 'validated', label: 'Test cases prepared', detail: `${prepared[1]} validated · ${prepared[2]}` }
      if (entries.at(-1)?.key === count.key) entries[entries.length - 1] = count
      else entries.push(count)
      continue
    }
    const received = /^(Inputs|Revised sources) accepted\.$/.exec(event)
    entries.push({
      label: received ? 'Files received' : step ? STAGES[step.stage] : 'Run update',
      detail: received ? (isRevision ? 'Updated files are ready to check.' : 'The brief and documents were accepted.')
        : step?.detail || event,
    })
  }
  return entries
}

export function formatRunTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return ''
  const elapsed = Math.floor(seconds)
  const minutes = Math.floor(elapsed / 60)
  return minutes ? `${minutes}m ${String(elapsed % 60).padStart(2, '0')}s` : `${elapsed}s`
}
