import { useState } from 'react'
import { ChartColumn, ClipboardList, FileText } from 'lucide-react'
import { WorkspaceDisclosure } from './WorkspaceDisclosure.jsx'

function JsonDetails({ icon, label, value }) {
  const [visited, setVisited] = useState(false)
  if (value == null) return null
  return <WorkspaceDisclosure icon={icon} label={label} onToggle={event => { if (event.currentTarget.open) setVisited(true) }}>
    {visited && <pre role="region" tabIndex={0} aria-label={`${label} JSON`}>{JSON.stringify(value, null, 2)}</pre>}
  </WorkspaceDisclosure>
}

export function RunArtifacts({ requirements, scorecards, report }) {
  return <div className="run-artifacts workspace-disclosure-group forge-reveal">
    <JsonDetails icon={ClipboardList} label="Requirements" value={requirements} />
    <JsonDetails icon={ChartColumn} label="Scorecards" value={scorecards} />
    <JsonDetails icon={FileText} label="Run report" value={report} />
  </div>
}
