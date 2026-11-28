import React from 'react'
import { buildProgress } from './run-progress.js'
import './run-progress.css'

const stageLabels = {
  complete: 'Done',
  current: 'In progress',
  pending: 'Waiting',
  stopped: 'Stopped',
}

export function RunProgress({ job, error }) {
  const { message, detail, steps, count } = buildProgress(job, error)
  return (
    <section className="run-progress" aria-labelledby="progress-heading">
      <h2 id="progress-heading">Run progress</h2>
      <ol className="run-progress-steps" role="list" aria-label="Run stages">
        {steps.map(({ label, state }) => (
          <li key={label} data-stage-state={state} aria-current={state === 'current' ? 'step' : undefined}>
            <strong>{label}</strong>
            <small>{stageLabels[state]}</small>
          </li>
        ))}
      </ol>
      <p className="run-progress-status" role="status">
        <strong>{message}</strong>
        {detail && <span>{detail}</span>}
        {count && <span>{count.pass} · {count.checked} of {count.total} cases scored</span>}
      </p>
      {count && (
        <progress className="run-progress-meter" aria-label={`${count.pass} cases scored`} value={count.checked} max={count.total} />
      )}
      {job.events?.length > 0 && (
        <details className="run-progress-log">
          <summary>Progress log</summary>
          <ol>{job.events.map((entry, index) => <li key={index}>{entry}</li>)}</ol>
        </details>
      )}
    </section>
  )
}
