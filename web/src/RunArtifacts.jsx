import { useState } from 'react'

function JsonDetails({ label, value }) {
  const [visited, setVisited] = useState(false)
  if (value == null) return null
  return <details onToggle={event => { if (event.currentTarget.open) setVisited(true) }}>
    <summary>{label}</summary>{visited && <pre className="forge-disclosure-body">{JSON.stringify(value, null, 2)}</pre>}
  </details>
}

export function RunArtifacts({ requirements, scorecards, report }) {
  return <div className="run-artifacts forge-reveal">
    <JsonDetails label="Requirements" value={requirements} />
    <JsonDetails label="Scorecards" value={scorecards} />
    <JsonDetails label="Run report" value={report} />
  </div>
}
