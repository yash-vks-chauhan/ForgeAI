import assert from 'node:assert/strict'
import { test } from 'node:test'
import { nextRunAction } from '../src/run-next-action.js'

const current = { isCurrent: true, approved: true }
const draft = { isCurrent: false, approved: false }
const ready = { status: 'completed', has_agent: true }

test('completed agents can open chat and supported source updates take priority', () => {
  assert.deepEqual(nextRunAction(ready, current), { label: 'Try your agent' })
  assert.equal(nextRunAction({ status: 'running' }, current), null)
  const gaps = { ...ready, can_revise: true, document_readiness: { topic_gaps: ['Branch hours'] } }
  assert.deepEqual(nextRunAction(gaps, current), {
    label: 'Update sources', target: 'revision-source-files',
  })
  assert.deepEqual(nextRunAction({ ...gaps, can_revise: false, has_agent: false }, current), {
    label: 'Review missing evidence', target: 'readiness-heading',
  })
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
