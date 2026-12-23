import { useEffect, useLayoutEffect, useState } from 'react'
import { Check, ChevronRight, CircleAlert, CircleCheck, CircleDot, Clock3, Info, Pause, Play } from 'lucide-react'
import { RunDetails } from './BuildResults.jsx'
import { ForgeMotion } from './ForgeMotion.jsx'
import { LoadingStatus, SkeletonLines } from './LoadingSkeleton.jsx'
import { agentIdentity } from './agent-identity.js'
import { formatRunTime, runPresentation } from './run-progress.js'
import { useMovingIndicator } from './use-moving-indicator.js'
import documentStack from '../design/forgeai-readiness-documents.webp'

const stageLabels = ['Read sources', 'Write instructions', 'Test responses', 'Prepare results']
const stageShapes = ['page', 'forge', 'reply', 'forge']
const statusLabels = { reconnecting: 'Reconnecting', ready: 'Completed', stopped: 'Build stopped' }
const motionQuery = '(prefers-reduced-motion: reduce)'

function Elapsed({ job }) {
  const [now, setNow] = useState(() => performance.now())
  const running = job.status === 'running'
  useEffect(() => {
    if (!running) return
    const tick = () => setNow(performance.now())
    tick()
    const interval = window.setInterval(tick, 250)
    document.addEventListener('visibilitychange', tick)
    return () => { clearInterval(interval); document.removeEventListener('visibilitychange', tick) }
  }, [running])
  const seconds = running ? Math.max(0, Math.floor((now - job.clockOrigin) / 1000))
    : job.elapsed_seconds ?? job.report?.usage?.elapsed_seconds
  return <div className="clock"><Clock3 size={15} aria-hidden="true" /><span>Elapsed</span>
    <time dateTime={Number.isFinite(seconds) ? `PT${Math.floor(seconds)}S` : undefined}>{formatRunTime(seconds)}</time></div>
}

function WaitNotice({ status, origin }) {
  const [longWait, setLongWait] = useState(false)
  useEffect(() => {
    if (status !== 'running' || !Number.isFinite(origin)) return
    const delay = origin + 300_000 - performance.now()
    if (delay <= 0) { setLongWait(true); return }
    const timer = setTimeout(() => setLongWait(true), delay)
    return () => clearTimeout(timer)
  }, [origin, status])
  const reconnecting = status === 'reconnecting'
  if (!reconnecting && !(status === 'running' && longWait)) return null
  const Icon = reconnecting ? CircleAlert : Info
  return <div className="wait-note" role="status"><Icon size={18} aria-hidden="true" /><p>{reconnecting
    ? 'ForgeAI will check again automatically. You can also reopen this run from the workspace.'
    : 'This build is still running. You can leave this screen and reopen it from the workspace.'}</p></div>
}

function ActivityCard({ view, events, details }) {
  const active = view.status === 'running'
  return <section className="detail-card" aria-label="Progress log">
    <div className="detail-heading"><h2>Progress log</h2>{details}</div>
    {active && events.length === 0 ? <div className="skeleton-milestones" aria-busy="true">
      <LoadingStatus>Waiting for the first build update…</LoadingStatus>
      <SkeletonLines widths={[56, 74, 43]} />
    </div> : <ol className="milestones" aria-label="Recent build activity, latest first">
      {view.milestones.map((entry, index) => {
        const current = index === 0 && active
        const finished = view.status === 'ready' || entry.done
        const Icon = index === 0 && view.status === 'stopped' ? CircleAlert
          : current || !finished ? CircleDot : Check
        return <li key={entry.key + index} aria-current={current || undefined}>
          <Icon size={14} aria-hidden="true" />
          <h3>{entry.label}</h3>
          {current && entry.pass && view.count && <span>{view.count.checked} / {view.count.total}</span>}
        </li>
      })}
    </ol>}
  </section>
}

function SourceCard({ job, sourceCount, readiness }) {
  const report = job.document_readiness
  const paths = report?.indexed_paths ?? job.requirements?.sources?.filter(s => s.kind !== 'source_policy').map(s => s.path) ?? []
  const total = report?.usable_files ?? (paths.length || null)
  const gaps = report?.topic_gaps ?? job.requirements?.topics?.filter(topic => topic.status === 'unsupported') ?? []
  const fileIssues = (report?.skipped_inputs?.length ?? 0) + (report?.pdf_page_issues?.length ?? 0)
    + (report?.duplicate_files?.length ?? 0)
  const working = job.status === 'running'
  const pending = working && total == null
  const reading = sourceCount ? `Reading ${sourceCount} ${sourceCount === 1 ? 'file' : 'files'}` : 'Reading source files'
  const summary = total != null ? `${total} ${total === 1 ? 'file' : 'files'} indexed`
    : working ? reading : 'Source checks unavailable'
  const status = fileIssues ? `${fileIssues} file ${fileIssues === 1 ? 'finding' : 'findings'} to review`
    : gaps.length ? `${gaps.length} ${gaps.length === 1 ? 'topic needs' : 'topics need'} a source`
    : !report?.coverage_reviewed && working ? pending ? 'Checking documents' : 'Checking source coverage'
    : report?.coverage_reviewed ? 'File checks passed' : 'Coverage not reviewed'
  const Icon = fileIssues || gaps.length ? Info : report?.coverage_reviewed ? CircleCheck : CircleDot
  return <section className="detail-card" aria-label="Source readiness">
    <div className="detail-heading"><h2>Source readiness</h2>{readiness}</div>
    <div className="source-summary">
      <div><p className="source-summary-title">{summary}</p>
        {paths.length > 0 ? <p className="source-summary-files">
          {paths.slice(0, 2).map(path => <span key={path}>{path}</span>)}
          {paths.length > 2 && <span>+{paths.length - 2} more</span>}
        </p> : pending && <SkeletonLines widths={[83]} className="source-readiness-placeholder" />}
      </div>
      <img className="source-illustration" src={documentStack} width="53" height="53" alt="" />
    </div>
    <p className="source-evidence" key={status}><Icon size={15} aria-hidden="true" />{status}</p>
  </section>
}

export function RunProgress({ job, error, title, versionNumber, sourceCount, isRevision, children, readiness,
  loadPreview, onSources, onDownload, downloading }) {
  const view = runPresentation(job, error, isRevision)
  const steps = useMovingIndicator('[aria-current="step"] .stage-icon')
  const [paused, setPaused] = useState(false)
  const [reduced, setReduced] = useState(() => matchMedia(motionQuery).matches)
  // A new run replaces a potentially scrolled form. Keep later polls in place.
  useLayoutEffect(() => {
    window.scrollTo({ top: 0, left: 0, behavior: 'instant' })
  }, [])
  useEffect(() => {
    const media = matchMedia(motionQuery)
    const update = () => setReduced(media.matches)
    update()
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])
  const active = view.status === 'running'
  const ready = view.status === 'ready'
  const status = active ? `Step ${view.stage + 1} of ${stageLabels.length}` : statusLabels[view.status]
  const shape = ready ? 'tick' : stageShapes[view.stage]
  const actions = ready || view.status === 'stopped'
  const count = actions ? null : view.count
  const details = <RunDetails job={job} title={title} versionNumber={versionNumber} loadPreview={loadPreview} onSources={onSources}
    onDownload={onDownload} downloading={downloading} trigger={
      <button type="button" className="detail-action">Technical details<ChevronRight size={13} aria-hidden="true" /></button>
    } />
  return <section className="build-monitor" aria-label="Build progress" data-paused={paused}>
    <div className="page-heading"><div><h1>Build progress</h1><p>{agentIdentity(title).title}</p></div><Elapsed job={job} /></div>
    <div className="build-card">
      <div className="build-hero" data-build-state={view.status}>
        <div className="build-art"><ForgeMotion shape={shape} paused={paused || (!active && !ready)} /></div>
        <div className="hero-copy">
          <p className="build-status">
            {ready ? <CircleCheck size={14} aria-hidden="true" /> : active ? <span aria-hidden="true" />
              : <CircleAlert size={14} aria-hidden="true" />}
            {status}
          </p>
          <div aria-live="polite" aria-atomic="true">
            <h2 key={view.heading} className="motion-enter">{view.heading}</h2>
          </div>
          <p key={view.description} className="hero-description motion-enter">{view.description}</p>
          {count && <div className="test-count">
            <progress className="sr-only" value={count.checked} max={count.total} aria-label={`Cases scored in ${count.pass}`} />
            <span>{count.checked} of {count.total} checked</span>
            <span className="test-track" aria-hidden="true"><span style={{ transform: `scaleX(${count.checked / count.total})` }} /></span>
          </div>}
          {actions && <div className="hero-actions motion-enter">{children}</div>}
        </div>
        {active && !reduced && <button type="button" className="motion-toggle"
          aria-label={paused ? 'Play motion' : 'Pause motion'} onClick={() => setPaused(!paused)}>
          {paused ? <Play size={13} /> : <Pause size={13} />}
          <span>{paused ? 'Play' : 'Pause'}</span>
        </button>}
      </div>
      <ol ref={steps} className="build-stages" aria-label="Build stages">{view.steps.map(({ state }, i) =>
        <li key={i} data-status={state === 'complete' ? 'done' : state} aria-current={state === 'current' ? 'step' : undefined}>
          <span className="stage-icon" aria-hidden="true">{state === 'complete' ? <Check size={13} /> : state === 'stopped' ? '!' : <span className="stage-ring" />}</span>
          {i === 1 && view.isRevision ? 'Prepare revision' : stageLabels[i]}<span className="sr-only"> {state}</span>
        </li>)}</ol>
    </div>
    <WaitNotice status={view.status} origin={job.clockOrigin} />
    <div className="build-details">
      <SourceCard job={job} sourceCount={sourceCount} readiness={readiness} />
      <ActivityCard view={view} events={job.events ?? []} details={details} />
    </div>
  </section>
}
