import { Check, ChevronDown, CircleAlert, Clock3, FileText, ListChecks, PackageCheck } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { buildLog, buildProgress, formatRunTime } from './run-progress.js'
import { Mark } from './Brand.jsx'
import { BuildBackdrop } from './backdrops.jsx'
import { RecoveryNotice } from './RecoveryNotice.jsx'
import graphiteDocuments from '../design/forgeai-source-documents.svg'
import silverDocuments from '../design/forgeai-source-documents-dark.svg'
import graphiteSeal from '../design/forgeai-check-seal.svg'
import silverSeal from '../design/forgeai-check-seal-dark.svg'

const stageIcons = [<FileText />, <Mark size={21} />, <ListChecks />, <PackageCheck />]
const stageLabels = { pending: 'Queued', stopped: 'Stopped', complete: 'Done', current: 'In progress' }

function ProgressLog({ events, isRevision }) {
  if (!events?.length) return null
  const entries = buildLog(events, isRevision)
  return (
    <details className="run-progress-log">
      <summary><ListChecks aria-hidden="true" /><span>Progress log</span><ChevronDown aria-hidden="true" /></summary>
      <ol className="run-timeline" aria-label="Recent run updates">
        {entries.map(({ label, detail }, index) => (
          <li key={index}><strong>{label}</strong><p>{detail}</p></li>
        ))}
      </ol>
      <details className="run-raw-events">
        <summary>Raw events</summary>
        <ol>{events.map((entry, index) => <li key={index}>{entry}</li>)}</ol>
      </details>
    </details>
  )
}

export function RunProgress({ job, error, dark, title, sourceCount, onBuild, compact = false, children, readiness }) {
  const { message, detail, steps, count, isRevision, state } = buildProgress(job, error)
  const complete = steps.filter((step) => step.state === 'complete').length
  const ready = state === 'complete'
  const stopped = state === 'stopped'
  const reconnecting = Boolean(error && job.status === 'running')
  const heading = ready ? (job.has_agent ? (isRevision ? 'Revision ready to review' : 'Your agent is ready') : message)
    : stopped ? message : isRevision ? 'Checking your revision' : 'Building your agent'
  const time = formatRunTime(job.elapsed_seconds ?? job.report?.usage?.elapsed_seconds)
  const activity = count ? `${count.pass} · ${count.checked} of ${count.total} cases scored` : detail
  const log = <ProgressLog events={job.events} isRevision={isRevision} />
  if (compact) return log

  return (
    <section className="run-page" data-build-state={ready ? 'ready' : stopped ? 'stopped' : 'running'} aria-label="Run progress">
      <div className="run-art" data-stage={complete} aria-hidden="true">
        <BuildBackdrop dark={dark} still={ready || stopped} />
        <div className="run-object">
          <img className="run-documents" src={dark ? silverDocuments : graphiteDocuments} width={116} height={116} alt="" />
          <div className="run-mark"><Mark size={112} /></div>
          {ready && <img className="run-seal" src={dark ? silverSeal : graphiteSeal} width={45} height={45} alt="" />}
        </div>
      </div>
      <div className="run-details">
        <div className="run-heading">
          <h2>{heading}</h2>
          <p>{title}{sourceCount > 0 && ` · ${sourceCount} source ${sourceCount === 1 ? 'document' : 'documents'}`}</p>
        </div>
        <div className="run-meter">
          <Progress className="run-progress" aria-label="Build stages completed"
            aria-valuetext={`${complete} of ${steps.length} stages complete`} value={100 * complete / steps.length} />
          {time && <span><Clock3 aria-hidden="true" />{time}<span className="sr-only"> elapsed</span></span>}
        </div>
        <ol className="run-stages" aria-label="Build stages">
          {steps.map((step, index) => (
            <li key={step.label} data-status={step.state === 'current' ? 'active' : step.state}
              aria-current={step.state === 'current' ? 'step' : undefined}>
              <span className="run-stage-icon" aria-hidden="true">{step.state === 'complete' ? <Check /> : step.state === 'stopped' ? <CircleAlert /> : stageIcons[index]}</span>
              <div>
                <span className="run-stage-title">{step.label}</span>
                {step.state === 'current' && !reconnecting && activity && <p role="status">{activity}</p>}
                {step.state === 'stopped' && count && <p>{activity}</p>}
              </div>
              {step.state === 'current' || step.state === 'stopped'
                ? <span className="run-stage-status">{stageLabels[step.state]}</span>
                : <span className="sr-only">{stageLabels[step.state]}</span>}
            </li>
          ))}
        </ol>
        {reconnecting && <RecoveryNotice title={message} detail="The last known stage is shown above. ForgeAI will check again automatically." reconnecting />}
        {stopped && <RecoveryNotice title="Next step" detail={detail}>{children}</RecoveryNotice>}
        {ready && children}
        {job.status === 'running' && (
          <div className="run-resume">
            <p>Return from Build run in the header.</p>
            <Button type="button" variant="outline" size="sm" onClick={onBuild}>Back to builder</Button>
          </div>
        )}
        <div className="run-disclosures">{readiness}{log}</div>
      </div>
    </section>
  )
}
