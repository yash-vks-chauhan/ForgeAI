import assert from 'node:assert/strict'
import { test } from 'node:test'
import { nextRunAction, runDetailView, runSummary } from '../src/run-next-action.js'

const current = { isCurrent: true, approved: true }
const draft = { isCurrent: false, approved: false }
const ready = { status: 'completed', has_agent: true }

test('completed agents can open chat and supported source updates take priority', () => {
  assert.deepEqual(nextRunAction(ready, current), { label: 'Try your agent' })
  assert.equal(nextRunAction({ status: 'running' }, current), null)
  const gaps = { ...ready, can_revise: true, document_readiness: { topic_gaps: ['Branch hours'] } }
  assert.deepEqual(nextRunAction(gaps, current), {
    label: 'Review source coverage', target: 'readiness-heading',
  })
  assert.deepEqual(nextRunAction({ ...gaps, can_revise: false, has_agent: false }, current), {
    label: 'Review missing evidence', target: 'readiness-heading',
  })
})

test('source and evaluation review actions open the appropriate view', () => {
  for (const target of ['readiness-heading', 'revision-heading', 'schedule-case-hours', 'source-case-deposit', 'revision-case-renewal']) {
    assert.equal(runDetailView(target), 'sources')
  }
  for (const target of ['replay-case-renewal', 'partial-case-bytes', 'results-heading']) {
    assert.equal(runDetailView(target), 'overview')
  }
})

test('approved revisions use current approval, even when earlier check expectations fail', () => {
  const job = {
    ...ready,
    revision: { status: 'completed', approval_eligible: true, effective_score: { passed: 20, total: 20 } },
    report: { score: { quality_pass: false }, remaining_failures: [{ case_id: 'stale' }] },
  }
  assert.equal(runSummary(job, current), 'Current source revision')
  assert.equal(runSummary(job, draft), 'Draft ready for review')
  assert.deepEqual(nextRunAction(job, current), { label: 'Try your agent' })
})

test('an interrupted build with a score is still incomplete', () => {
  const job = { ...ready, run_status: 'incomplete', report: { score: { quality_pass: true } } }
  assert.equal(runSummary(job, current), 'Evaluation incomplete')
  assert.equal(runSummary({ ...job, run_status: 'cancelled' }, current), 'Build cancelled')
})

test('draft review points to a recorded failure or its review section and skips passing checks', () => {
  const job = {
    ...ready,
    revision: {
      approval_eligible: false,
      new_evidence_checks: [{ case_id: 'hours', outcome: 'pass' }],
      regressions: ['renewal'],
    },
    report: { remaining_failures: [{ case_id: 'renewal' }] },
  }
  assert.deepEqual(nextRunAction(job, draft), {
    label: 'Review failed check', target: 'replay-case-renewal',
  })
  assert.deepEqual(nextRunAction({ ...job, report: null }, draft), {
    label: 'Review failed check', target: 'revision-case-renewal',
  })
  job.revision.new_evidence_checks[0].outcome = 'fail'
  assert.deepEqual(nextRunAction(job, draft), {
    label: 'Review failed check', target: 'source-case-hours',
  })
  job.revision = { approval_eligible: false }
  assert.deepEqual(nextRunAction(job, draft), {
    label: 'Review revision', target: 'revision-heading',
  })
})
