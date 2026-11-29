import { Check, CircleAlert, FileText, ListChecks, PackageCheck } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { buildProgress } from './run-progress.js'
import { Mark } from './Brand.jsx'
import { ThreadsBackdrop } from './backdrops.jsx'
import graphiteDocuments from '../design/forgeai-source-documents.svg'
import silverDocuments from '../design/forgeai-source-documents-dark.svg'
import graphiteSeal from '../design/forgeai-check-seal.svg'
import silverSeal from '../design/forgeai-check-seal-dark.svg'

const stageIcons = [<FileText />, <Mark size={21} />, <ListChecks />, <PackageCheck />]

export function RunProgress({ job, error, dark, title, sourceCount, onBuild, compact = false, children }) {
  const { message, detail, steps, count } = buildProgress(job, error)
  const complete = steps.filter(({ state }) => state === 'complete').length
  const ready = complete === steps.length
  const stopped = steps.some(({ state }) => state === 'stopped')
  const heading = ready && job.has_agent ? (job.revision ? 'Revision ready to review' : 'Your agent is ready') : job.status === 'running' && !error ? (job.revision ? 'Checking your revision' : 'Building your agent') : message
  const log = job.events?.length > 0 && (
    <details className="run-progress-log">
      <summary>Progress log</summary>
      <ol>{job.events.map((entry, index) => <li key={index}>{entry}</li>)}</ol>
    </details>
  )
  if (compact) return log

  return (
    <section className="run-page" data-build-state={ready ? 'ready' : stopped ? 'stopped' : 'running'} aria-label="Run progress">
      <div className="run-art" data-stage={complete} aria-hidden="true">
        <ThreadsBackdrop dark={dark} className="run-threads" build still={ready || stopped} />
        <div className="run-object">
          <img className="run-documents" src={dark ? silverDocuments : graphiteDocuments} width={116} height={116} alt="" />
          <div className="run-mark"><Mark size={112} /></div>
          {ready && <img className="run-seal" src={dark ? silverSeal : graphiteSeal} width={45} height={45} alt="" />}
        </div>
      </div>
      <div className="run-details">
        <div className="run-heading"><h2>{heading}</h2><p>{title}{sourceCount > 0 && ` · ${sourceCount} source ${sourceCount === 1 ? 'document' : 'documents'}`}</p></div>
        <Progress className="run-progress" aria-label="Build stages completed" aria-valuetext={`${complete} of ${steps.length} stages complete`} value={100 * complete / steps.length} />
        <ol className="run-stages" aria-label="Build stages">
          {steps.map(({ label, state }, index) => (
            <li key={label} data-status={state === 'current' ? 'active' : state}
              aria-current={state === 'current' ? 'step' : undefined}>
              <span className="run-stage-icon" aria-hidden="true">{state === 'complete' ? <Check /> : state === 'stopped' ? <CircleAlert /> : stageIcons[index]}</span>
              <div><span className="run-stage-title">{label}</span>
                {(state === 'current' || state === 'stopped') && detail && <p>{detail}</p>}
              </div>
              {state === 'current' && <span className="run-stage-status">In progress</span>}
            </li>
          ))}
        </ol>
        <div className="run-next">
          <p role="status">{count ? `${count.pass} · ${count.checked} of ${count.total} cases scored` : message === heading ? detail : message}</p>
          {job.status === 'running' && <Button type="button" variant="outline" size="sm" onClick={onBuild}>Back to builder</Button>}
          {children}
          {log}
        </div>
      </div>
    </section>
  )
}
