import { useRef, useState } from 'react'
import { ArrowRight, ChevronDown, ChevronRight, CircleAlert, CircleCheck, FileQuestionMark, FileText, Plus, UploadCloud } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DialogClose } from '@/components/ui/dialog'
import { agentIdentity } from './agent-identity.js'
import { ReaderContent, sourceFormat } from './IndexedPreview.jsx'
import { DetailHeading, WorkspaceDetailPanel } from './WorkspaceDetailPanel.jsx'

function IndexedDocuments({ sources, topics, changes, loadPreview, onSelect }) {
  return <ul className="workspace-row-list" aria-label="Indexed source documents">
    {sources.map((source) => {
      const { id, path, kind } = source
      const covered = topics.filter(({ status, evidence }) =>
        status === 'supported' && evidence?.some(entry => entry.source_path === path))
      const description = kind === 'source_policy' ? 'Source catalogue' :
        [...new Set(covered.map(({ topic }) => topic))].slice(0, 2).join(' · ')
      const added = changes?.[path]?.before == null && changes?.[path]?.after != null
      const canPreview = Boolean(id && loadPreview)
      const content = <>
        <span className="detail-row-icon"><FileText size={20} aria-hidden="true" /></span>
        <span className="detail-row-copy">
          <strong>{path}{added && <small>New</small>}</strong>
          <small>{description || sourceFormat(source)}</small>
        </span>
        {canPreview && <ChevronRight aria-hidden="true" size={16} />}
      </>
      return <li key={id || path}>
        {canPreview ? <button type="button" className="workspace-file-row detail-row" aria-label={'Preview ' + path}
          aria-haspopup="dialog" onClick={event => onSelect(id, event.currentTarget)}>{content}</button>
          : <div className="detail-row">{content}</div>}
      </li>
    })}
  </ul>
}

function FileChecks({ report, caption, title, children }) {
  const { duplicate_files: duplicates = [], pdf_page_issues: issues = [], skipped_inputs: skipped = [] } = report || {}
  return <>
    <DetailHeading title={caption} caption={title} />
    {report && <dl className="detail-pairs">
      {Number.isInteger(report.usable_files) && <div><dt>Indexed</dt><dd>{report.usable_files} usable</dd></div>}
      <div><dt>Skipped</dt><dd>{skipped.length || 'None'}</dd></div>
      <div><dt>Duplicates</dt><dd>{duplicates.length || 'None'}</dd></div>
      {issues.length > 0 && <div><dt>Pages with extraction issues</dt><dd>{issues.length}</dd></div>}
    </dl>}
    {duplicates.length > 0 && <section className="detail-note">
      <h4>Exact duplicates</h4>
      {duplicates.map(({ path, matches }) => <p key={path}>{path} matches {matches}.</p>)}
    </section>}
    {issues.length > 0 && <section className="detail-note">
      <h4>PDF pages that need attention</h4>
      {issues.map(({ path, page, reason, action }) =>
        <p key={path + ':' + page}>{path}, page {page}. {reason} {action}</p>)}
    </section>}
    {skipped.length > 0 && <section className="detail-note">
      <h4>Skipped inputs</h4>
      {skipped.map(({ path, reason, action }) => <p key={path + ':' + reason}>{path}. {reason} {action}</p>)}
    </section>}
    {children}
  </>
}

function GapList({ gaps }) {
  return gaps.map(({ topic, evidence_requested: request, reason }) =>
    <section className="detail-note" key={topic}>
      <h4>{topic}</h4>
      {reason && <p>{reason}</p>}
      {request && request !== reason && <p>{request}</p>}
      {!request && !reason && <p>Add a source that covers this topic.</p>}
    </section>)
}

function gapTitle(gaps) {
  return gaps.length === 1 ? '1 topic needs a source' : gaps.length + ' topics need a source'
}

export function MissingTopics({ gaps, children }) {
  if (!gaps.length) return null
  const preview = gaps.slice(0, 2).map(gap => gap.topic).join(' and ')
  return <details className="missing-topics">
    <summary>
      <span className="detail-row-copy"><strong>{gapTitle(gaps)}</strong>
        <small>{preview}{gaps.length > 2 && ' +' + (gaps.length - 2) + ' more'}</small>
      </span>
      <span className="missing-toggle"><ChevronDown size={16} aria-hidden="true" /></span>
    </summary>
    <div className="missing-guidance"><GapList gaps={gaps} />{children}</div>
  </details>
}

export function DocumentReadiness({ report, sources = [], topics = [], changes, title, action, onUpdate, updatingDisabled,
  loadPreview, libraryExample, embedded = false, trigger }) {
  const [selected, setSelected] = useState(null)
  const returnFocus = useRef(null)
  const updateAfterClose = useRef(false)
  function show(id, element) {
    returnFocus.current = element
    setSelected(id)
  }
  const gaps = report?.topic_gaps ?? topics.filter(topic => topic.status === 'unsupported')
  const count = report?.usable_files ?? sources.filter(source => source.kind !== 'source_policy').length
  const caption = count ? count + (count === 1 ? ' file ready' : ' files ready') :
    report ? 'No files ready' : 'Source details unavailable'
  const issueCount = (report?.duplicate_files?.length || 0) + (report?.skipped_inputs?.length || 0)
    + (report?.pdf_page_issues?.length || 0)
  const sample = libraryExample && gaps.some(gap => /branch.*(?:hours|schedule)/i.test(gap.topic)) &&
    !sources.some(source => source.path.toLowerCase() === 'branch-hours.md')
  const update = onUpdate && <Button className="workspace-update-sources" type="button" disabled={updatingDisabled}
    onClick={() => onUpdate(false)}><Plus aria-hidden="true" />Update sources</Button>
  const files = { sources, topics, changes, loadPreview }
  const sections = [
    { id: 'overview', label: 'File checks', icon: CircleCheck, content: select =>
      <FileChecks report={report} title={agentIdentity(title).title} caption={caption}>
        {sources.length > 0 && <>
          <h4>Source files</h4>
          <IndexedDocuments {...files} onSelect={select} />
        </>}
      </FileChecks> },
    { id: 'gaps', label: 'Missing topics', icon: FileQuestionMark, content: <>
      <h3>{gaps.length ? gapTitle(gaps) : 'Source coverage'}</h3>
      <p className="detail-lead">{gaps.length ? 'The agent needs more information to answer ' + (gaps.length === 1 ? 'this question.' : 'these questions.')
        : report?.coverage_reviewed ? 'No evidence gaps were flagged.' : 'Coverage has yet to be reviewed.'}</p>
      <GapList gaps={gaps} />
    </> },
    ...sources.filter(source => source.id && loadPreview).map((source, i) => ({
      id: source.id, label: source.path, icon: FileText, group: i === 0 ? 'Documents' : null,
      hideMobileAction: true, content: <ReaderContent source={source} load={loadPreview} />,
    })),
  ]
  const panel = <WorkspaceDetailPanel title="Source readiness" sections={sections}
    description="Indexed files, file checks and supporting evidence."
    trigger={embedded ? trigger || <button className="detail-action" type="button">Details <ChevronRight size={12} aria-hidden="true" /></button> : null}
    open={selected !== null} initialId={selected} onOpenChange={open => setSelected(open ? 'overview' : null)}
    returnFocus={returnFocus} onAfterClose={() => {
      if (updateAfterClose.current) {
        updateAfterClose.current = false
        onUpdate?.(false)
      }
    }} action={onUpdate && <DialogClose asChild>
      <Button type="button" variant="outline" disabled={updatingDisabled} onClick={() => { updateAfterClose.current = true }}>
        <Plus aria-hidden="true" />Update sources
      </Button>
    </DialogClose>} />
  if (embedded) return panel

  return <section className="source-readiness workspace-insights" aria-labelledby="readiness-heading">
    <DetailHeading title="Sources" id="readiness-heading" caption={caption} statusIcon={count ? CircleCheck : CircleAlert}
      action={action || update} />
    <div className="detail-list-heading">
      <h3>Documents</h3>
      <button className="detail-link" type="button" aria-haspopup="dialog" onClick={event => show('overview', event.currentTarget)}>
        File checks{issueCount > 0 && ' · ' + issueCount + ' to review'}<ChevronRight aria-hidden="true" size={14} />
      </button>
    </div>
    {sources.length ? <IndexedDocuments {...files} onSelect={show} /> :
      <div className="workspace-pane-empty">
        <h3>{count ? 'File previews unavailable' : onUpdate ? 'Add your first source' : 'No indexed source documents'}</h3>
        {!count && <p>{onUpdate ? 'Upload reference files to give the agent something to cite.'
          : 'The recorded build did not index any files.'}</p>}
        {onUpdate && <Button type="button" onClick={() => onUpdate(false)} disabled={updatingDisabled}>
          <UploadCloud aria-hidden="true" />Choose files
        </Button>}
      </div>}
    <MissingTopics gaps={gaps}>
      {onUpdate && <Button type="button" variant="outline" size="sm" disabled={updatingDisabled}
        onClick={() => onUpdate(Boolean(sample))}>
        {sample ? 'Try the sample schedule' : 'Add supporting source'}<ArrowRight aria-hidden="true" />
      </Button>}
    </MissingTopics>
    {report && !report.coverage_reviewed && <p>Coverage of the requested topics has yet to be reviewed.</p>}
    {panel}
  </section>
}
