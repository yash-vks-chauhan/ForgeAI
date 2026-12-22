import { useEffect, useState } from 'react'
import { Check, ChevronRight, CircleAlert, Clock3, Copy, Info, Pause, Play, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from '@/components/ui/sheet'
import { BuildBackdrop } from './backdrops.jsx'
import { LoadingStatus, SkeletonBlock, SkeletonLines } from './LoadingSkeleton.jsx'
import { formatRunTime, runPresentation } from './run-progress.js'
import { useMovingIndicator } from './use-moving-indicator.js'
import documentStack from '../design/forgeai-readiness-documents.webp'

const stageLabels = ['Read sources', 'Write instructions', 'Test responses', 'Prepare results']
const statusLabels = { running: 'In progress', reconnecting: 'Reconnecting', ready: 'Build complete', stopped: 'Build stopped' }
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

function DetailSheet({ label, title, description, children }) {
  return <Sheet>
    <SheetTrigger asChild><button className="detail-action" type="button">{label}<ChevronRight size={12} aria-hidden="true" /></button></SheetTrigger>
    <SheetContent className="build-detail-sheet" showCloseButton={false}>
      <SheetHeader>
        <SheetTitle>{title}</SheetTitle>
        <SheetClose asChild>
          <Button type="button" variant="ghost" size="icon" aria-label="Close"><X aria-hidden="true" /></Button>
        </SheetClose>
        <SheetDescription>{description}</SheetDescription>
      </SheetHeader>
      <div className="build-detail-body">{children}</div>
    </SheetContent>
  </Sheet>
}

function RawEvents({ events }) {
  const [copyStatus, setCopyStatus] = useState('')
  useEffect(() => {
    if (copyStatus !== 'Copied') return
    const timer = setTimeout(() => setCopyStatus(''), 2200)
    return () => clearTimeout(timer)
  }, [copyStatus])
  async function copy() {
    try { await navigator.clipboard.writeText(events.join('\n')); setCopyStatus('Copied') }
    catch { setCopyStatus('Select the event text to copy it.') }
  }
  return <section className="raw-events">
    <div className="event-actions">
      <h3 className="detail-section-heading">Raw events</h3>
      {events.length > 0 && <Button type="button" size="sm" variant="outline" onClick={copy}>
        {copyStatus === 'Copied' ? <><Check aria-hidden="true" />Copied</> : <><Copy aria-hidden="true" />Copy events</>}
      </Button>}
    </div>
    <span role="status" className={!copyStatus || copyStatus === 'Copied' ? 'sr-only' : undefined}>{copyStatus}</span>
    {events.length > 0
      ? <ol className="event-list">{events.map((event, index) => <li key={index}>{event}</li>)}</ol>
      : <p>No raw events are available for this run.</p>}
  </section>
}

function ActivitySignal({ moving }) {
  return <span className="activity-signal" data-motion={moving} aria-hidden="true" />
}

function ActivityCard({ view, events, moving, runDetails }) {
  const active = view.status === 'running'
  const pending = active && events.length === 0
  return <section className="detail-card" aria-label="Progress log">
    <div className="detail-heading"><h2>Progress log</h2>
      <DetailSheet label="Technical details" title="Technical details" description={runDetails
        ? 'Run status, evaluation files and progress events.'
        : 'The latest raw events recorded for this run, in order.'}>
        {runDetails}
        {pending ? <div aria-busy="true"><LoadingStatus>Waiting for the first build event…</LoadingStatus>
          <SkeletonLines widths={[72, 89, 59]} />
        </div> : <RawEvents events={events} />}
      </DetailSheet>
    </div>
    {pending ? <div className="skeleton-milestones" aria-busy="true">
      <LoadingStatus>Waiting for the first build update…</LoadingStatus>
      <SkeletonLines widths={[41, 64]} />
    </div> : <ol className="milestones forge-reveal" aria-label="Recent build activity, latest first">
      {view.milestones.map((entry, index) => {
        const status = index === 0 ? (active ? 'active' : view.status) : entry.done ? 'done' : 'started'
        return <li key={entry.key + index} data-status={status} aria-current={index === 0 && active ? 'true' : undefined}>
          <span className="milestone-marker" aria-hidden="true">
            {status === 'active' || status === 'reconnecting' ? <ActivitySignal moving={moving} />
              : status === 'stopped' ? <CircleAlert size={14} /> : status === 'started' ? <span className="milestone-started" /> : <Check size={13} />}
          </span>
          <div className="milestone-description"><h3>{entry.label}</h3>
            <p>{index === 0 && active && entry.pass && view.count ? 'Scoring this set of responses.' : entry.detail}</p>
          </div>
          {index === 0 && active && entry.pass && view.count && <span className="milestone-count">{view.count.checked} / {view.count.total}</span>}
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
  const gap = gaps[0]
  const fileIssue = report?.skipped_inputs?.[0] ?? report?.pdf_page_issues?.[0] ?? report?.duplicate_files?.[0]
  const working = job.status === 'running'
  const pendingFiles = working && total == null
  const pendingCoverage = working && !report?.coverage_reviewed && !gap && !fileIssue
  const summary = total != null ? `${total} ${total === 1 ? 'file' : 'files'} indexed`
    : working ? sourceCount ? `Checking ${sourceCount} source ${sourceCount === 1 ? 'file' : 'files'}` : 'Checking source files' : 'Source checks unavailable'
  return <section className="detail-card" aria-label="Source readiness">
    <div className="detail-heading"><h2>Source readiness</h2>
      {readiness && <DetailSheet label="View source details" title="Source readiness" description="Indexed files, file checks and supporting evidence.">{readiness}</DetailSheet>}
    </div>
    {pendingFiles ? <div className="source-summary" aria-busy="true">
      <LoadingStatus>{summary}…</LoadingStatus>
      <SkeletonLines className="source-readiness-placeholder" widths={[42, 71]} />
      <SkeletonBlock width="54px" height="54px" radius="10px" />
    </div> : <div className="source-summary forge-reveal"><div><p className="source-summary-title">{summary}</p>
      <p className="source-summary-files">{paths.length ? <>
        {paths.slice(0, 2).map(path => <span key={path}>{path}</span>)}{paths.length > 2 && <span>+{paths.length - 2} more</span>}
      </> : !report && working ? 'Coverage will appear after the source checks.' : null}</p>
    </div><img className="source-illustration" src={documentStack} width="104" height="84" alt="" /></div>}
    {pendingCoverage ? <div className="source-evidence-placeholder" aria-busy="true">
      <LoadingStatus>Checking source coverage…</LoadingStatus>
      <SkeletonLines widths={[35, 72, 53]} />
    </div> : (report || gap) && <div className="source-evidence forge-reveal" data-attention={Boolean(gap || fileIssue)}>
      {gap || fileIssue || !report?.coverage_reviewed ? <Info size={17} aria-hidden="true" /> : <Check size={17} aria-hidden="true" />}
      <div><p className="evidence-category">{gap ? 'Evidence needed' : fileIssue ? 'File finding' : 'Source coverage'}</p>
        <h3>{gap?.topic ?? fileIssue?.path ?? (report?.coverage_reviewed ? 'No evidence gaps flagged' : 'Coverage review pending')}</h3>
        {(gap || fileIssue) && <p className="source-evidence-copy">{gap?.evidence_requested || gap?.reason || fileIssue?.action ||
          (fileIssue?.matches && `Matches ${fileIssue.matches}.`)}{gaps.length > 1 && ` · ${gaps.length - 1} more in source details`}</p>}
      </div>
    </div>}
  </section>
}

export function RunProgress({ job, error, title, sourceCount, isRevision, compact = false, children, readiness, runDetails }) {
  const view = runPresentation(job, error, isRevision)
  const steps = useMovingIndicator('[aria-current="step"] .stage-icon')
  const [paused, setPaused] = useState(false)
  const [reduced, setReduced] = useState(() => matchMedia(motionQuery).matches)
  useEffect(() => {
    const media = matchMedia(motionQuery)
    const update = () => setReduced(media.matches)
    update()
    media.addEventListener('change', update)
    return () => media.removeEventListener('change', update)
  }, [])
  const active = view.status === 'running'
  const moving = active && !paused && !reduced
  const activity = <ActivityCard view={view} events={job.events ?? []} moving={moving} runDetails={runDetails} />
  if (compact) return <div className="build-monitor compact-monitor">{activity}</div>
  return <section className="build-monitor" aria-label="Build progress">
    <div className="page-heading"><div><h1>Build progress</h1><p>{title}</p></div><Elapsed job={job} /></div>
    <div className="build-card">
      <div className="build-hero" data-build-state={view.status}>
        <BuildBackdrop paused={!moving} />
        <div className="hero-copy">
          <p className="build-status"><ActivitySignal moving={moving} />{statusLabels[view.status]}</p>
          <div aria-live="polite" aria-atomic="true">
            <h2 key={view.heading} className="motion-enter">{view.heading}</h2>
          </div>
          <p key={view.description} className="hero-description motion-enter">{view.description}</p>
          {view.count && (active || view.status === 'reconnecting') && <div className="test-count">
            <progress className="sr-only" value={view.count.checked} max={view.count.total} aria-label={`Cases scored in ${view.count.pass}`} />
            <span className="test-track" aria-hidden="true"><span style={{ transform: `scaleX(${view.count.checked / view.count.total})` }} /></span>
            <span>{view.count.checked} of {view.count.total} scored</span>
          </div>}
          {(view.status === 'ready' || view.status === 'stopped') && <div className="hero-actions motion-enter">{children}</div>}
        </div>
        {active && !reduced && <button type="button" className="motion-toggle"
          aria-label={paused ? 'Play motion' : 'Pause motion'} title={paused ? 'Play motion' : 'Pause motion'} onClick={() => setPaused(!paused)}>
          {paused ? <Play size={14} /> : <Pause size={14} />}
        </button>}
      </div>
      <ol ref={steps} className="build-stages" aria-label="Build stages">{view.steps.map(({ state }, i) =>
        <li key={i} data-status={state === 'complete' ? 'done' : state} aria-current={state === 'current' ? 'step' : undefined}>
          <span className="stage-icon" aria-hidden="true">{state === 'complete' ? <Check size={13} /> : state === 'stopped' ? '!' : <span className="stage-ring" />}</span>
          {i === 1 && view.isRevision ? 'Prepare revision' : stageLabels[i]}<span className="sr-only"> {state}</span>
        </li>)}</ol>
    </div>
    <WaitNotice status={view.status} origin={job.clockOrigin} />
    <div className="build-details"><SourceCard job={job} sourceCount={sourceCount} readiness={readiness} />{activity}</div>
  </section>
}
