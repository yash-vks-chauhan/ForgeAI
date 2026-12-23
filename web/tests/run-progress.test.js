import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildLog, buildProgress, formatRunTime, runClockOrigin, runPresentation } from '../src/run-progress.js'

const states = (view) => view.steps.map(({ state }) => state)
const running = (...events) => ({ status: 'running', events })

test('uses server notifications to take a build from source inspection to preparing results', () => {
  const sequence = [
    'Inputs accepted.',
    'Document checks available. Collecting requirements',
    'Generating the initial agent',
    'Generating and verifying the frozen evaluation suite',
    'Validated 10 cases (single 10/10)',
    'Evaluating baseline',
    'Scored 8 of 20 cases (baseline)',
    'Checking suggested questions against the selected agent',
  ]
  for (const [eventCount, stages] of [
    [1, ['current', 'pending', 'pending', 'pending']],
    [2, ['current', 'pending', 'pending', 'pending']],
    [3, ['complete', 'current', 'pending', 'pending']],
    [4, ['complete', 'complete', 'current', 'pending']],
    [8, ['complete', 'complete', 'complete', 'current']],
  ]) {
    assert.deepEqual(states(buildProgress(running(...sequence.slice(0, eventCount)))), stages)
  }
  assert.deepEqual(buildProgress(running(...sequence.slice(0, 7))).count, {
    checked: 8, total: 20, pass: 'Baseline',
  })
  assert.equal(buildProgress(running(...sequence)).count, null)
})

test('uses a bounded evaluation tail and resets the count between candidate passes', () => {
  const events = ['Scored 20 of 20 cases (baseline)', 'Generating an alternate prompt for the tournament']
  assert.deepEqual(states(buildProgress(running(...events))), ['complete', 'complete', 'current', 'pending'])
  assert.equal(buildProgress(running(...events)).count, null)
  assert.deepEqual(buildProgress(running('Scored 2 of 20 cases (tournament)')).count, {
    checked: 2, total: 20, pass: 'Second candidate',
  })
  assert.equal(buildProgress(running('Scored 20 of 20 cases (baseline)', 'Evaluating repair-1')).count, null)
  assert.deepEqual(buildProgress(running('Scored 3 of 20 cases (repair-1)')).count, {
    checked: 3, total: 20, pass: 'Repair 1',
  })
  assert.equal(buildProgress(running('Scored 21 of 20 cases (baseline)')).count, null)
})

test('recognizes that a finished frozen replay is followed by changed-source checks', () => {
  const events = [
    'Revised sources accepted.',
    'Scored 19 of 20 cases (baseline)',
    'Frozen replay finished (regression_evaluated)',
    'Checking changed source evidence',
    'Checked revised evidence for What are the branch hours?',
  ]
  const scored = buildProgress(running(...events.slice(0, 2)))
  assert.equal(scored.steps[1].label, 'Build revision')
  assert.deepEqual(scored.count, { checked: 19, total: 20, pass: 'Previous evaluation' })
  assert.deepEqual(states(buildProgress(running(...events.slice(0, 3)))), ['complete', 'complete', 'current', 'pending'])
  assert.equal(buildProgress(running(...events)).count, null)
  assert.deepEqual(states(buildProgress(running(...events, 'Source revision review finished'))), ['complete', 'complete', 'complete', 'current'])

  const interruptedReview = buildProgress({
    status: 'completed', run_status: 'incomplete',
    events: [...events, 'Source revision review finished'],
    report: { status: 'completed' },
    revision: { status: 'incomplete', approval_blockers: ['The changed evidence could not be verified within the run budget.'] },
  })
  assert.deepEqual(states(interruptedReview), ['complete', 'complete', 'stopped', 'pending'])
  assert.match(interruptedReview.detail, /changed evidence/)
})

test('distinguishes saved results with missed quality checks from incomplete evaluation and missing evidence', () => {
  const finished = {
    status: 'completed', run_status: 'completed', report: { score: { quality_pass: false } },
  }
  assert.deepEqual(states(buildProgress(finished)), ['complete', 'complete', 'complete', 'complete'])
  assert.equal(buildProgress(finished).message, 'Build results are available')

  const interrupted = {
    ...finished, run_status: 'incomplete', stop_reason: 'seconds_budget',
    events: ['Run finished (seconds_budget)'],
    report: { partial_evaluation: { revision: 'baseline', recorded: 4, total: 20 } },
  }
  const view = buildProgress(interrupted)
  assert.deepEqual(states(view), ['complete', 'complete', 'stopped', 'pending'])
  assert.deepEqual(view.count, { checked: 4, total: 20, pass: 'Baseline' })
  assert.equal(view.message, 'Build ended early')

  const evidence = buildProgress({ ...finished, run_status: 'insufficient_evidence' })
  assert.deepEqual(states(evidence), ['stopped', 'pending', 'pending', 'pending'])
  assert.equal(evidence.message, 'More source evidence is needed')
})

test('keeps last known progress during a reconnect and distinguishes a terminal server failure', () => {
  const job = running('Scored 9 of 20 cases (baseline)')
  const reconnecting = buildProgress(job, 'Server unavailable.')
  assert.equal(reconnecting.message, 'Connection interrupted. Retrying…')
  assert.equal(reconnecting.detail, 'Server unavailable.')
  assert.equal(reconnecting.count.checked, 9)
  assert.equal(reconnecting.steps[2].state, 'current')

  const failed = buildProgress({ ...job, status: 'failed', error: 'The build stopped unexpectedly.' })
  assert.equal(failed.steps[2].state, 'stopped')
  assert.equal(failed.count.checked, 9)
  assert.equal(failed.detail, 'The build stopped unexpectedly.')
})


test('the readable log groups real scoring updates without hiding different passes', () => {
  const events = [
    'Inputs accepted.',
    'Scored 1 of 20 cases (baseline)',
    'Scored 6 of 20 cases (baseline)',
    'Evaluating repair-1',
    'Scored 3 of 20 cases (repair-1)',
    'Run finished (seconds_budget)',
  ]
  const log = buildLog(events, false)
  assert.equal(log[0].label, 'Files received')
  assert.deepEqual(log.filter((entry) => entry.pass).map(({ detail }) => detail), [
    '6 of 20 cases scored', '3 of 20 cases scored',
  ])
  assert.equal(log.at(-1).detail, 'Time limit reached')
})

test('latest activity distinguishes a partial pass, a finished evaluation and a ready agent', () => {
  const events = ['Generating the initial agent', 'Evaluating baseline', 'Scored 3 of 20 cases (baseline)']
  const view = runPresentation(running(...events))
  assert.equal(view.heading, 'Testing responses')
  assert.deepEqual(view.milestones.map(item => item.label), ['Baseline evaluation', 'Agent instructions drafted'])
  assert.equal(view.milestones[1].done, true)
  assert.equal(runPresentation(running(...events), 'Offline').status, 'reconnecting')
  assert.equal(runPresentation(running(...events, 'Run finished (no_improvement)')).status, 'running')
  const partial = runPresentation({ status: 'completed', run_status: 'incomplete', stop_reason: 'seconds_budget', events,
    report: {partial_evaluation: { revision: 'baseline', total: 20, recorded: 3 }} })
  assert.equal(partial.status, 'stopped')
  assert.match(partial.description, /3 of 20/)
  assert.equal(partial.milestones[1].done, false)
  const ready = runPresentation({ status: 'completed', has_agent: true, report: {score: {passed: 18, total: 20}} })
  assert.equal(ready.heading, 'Your agent is ready')
  assert.match(ready.description, /18 of 20/)
})

test('only a ready chat agent with a perfect score gets the all-passed message', () => {
  const job = { status: 'completed', has_agent: true, report: { score: { passed: 20, total: 20 } } }
  const ready = runPresentation(job)
  assert.equal(ready.description, 'All 20 checks passed. Review the results or try a question.')
  assert.equal(ready.milestones[0].label, 'All checks passed')
  assert.equal(ready.milestones[0].done, true)
  for (const fields of [
    { status: 'running' }, { run_status: 'incomplete' }, { has_agent: false },
    { revision: { status: 'completed' } }, { report: {} },
    { report: { score: { passed: 0, total: 0 } } },
    { report: { score: { passed: 18, total: 20 } } },
    { report: { score: { passed: 20, total: 20, quality_pass: false } } },
  ]) {
    const view = runPresentation({ ...job, ...fields })
    assert.doesNotMatch(view.description, /try a question/)
    assert.notEqual(view.milestones[0].label, 'All checks passed')
  }
})

test('optional suggested question verification reflects saved questions', () => {
  const events = ['Checking suggested questions against the selected agent']
  const job = { status: 'completed', has_agent: true, events }
  assert.equal(runPresentation(running(...events)).milestones[0].label, 'Verifying suggested questions')
  const noSuggestions = runPresentation({ ...job, suggested_questions: [] }).milestones[1]
  assert.equal(noSuggestions.label, 'Question review finished')
  assert.equal(noSuggestions.done, true)
  const saved = runPresentation({ ...job, suggested_questions: [{ question: 'Who can apply?' }] })
  assert.equal(saved.milestones[1].label, 'Suggested questions verified')
})

test('elapsed time anchors to server observations and survives a delayed poll', () => {
  const origin = runClockOrigin(undefined, 138, 3000)
  assert.equal(formatRunTime((4000 - origin) / 1000), '02:19')
  assert.equal(runClockOrigin(origin, 139, 4900), origin)
  assert.equal(runClockOrigin(origin, 147, 10000), -137000)
  assert.equal(formatRunTime(undefined), '—')
})

test('case preparation becomes a finished milestone only after scoring starts', () => {
  const validation = 'Validated 20 cases (cross 3/3)'
  const preparing = runPresentation(running(validation))
  assert.equal(preparing.milestones[0].label, 'Preparing test cases')
  const scoring = runPresentation(running(validation, 'Evaluating baseline', 'Scored 1 of 20 cases (baseline)'))
  const prepared = scoring.milestones[1]
  assert.equal(prepared.label, 'Test cases prepared')
  assert.equal(prepared.detail, '20 test cases verified.')
  assert.equal(prepared.done, true)
})
