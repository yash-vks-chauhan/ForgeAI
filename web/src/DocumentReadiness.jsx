import { ArrowRight, ChevronRight, CircleAlert, CircleCheck, FileQuestionMark, FileText, ListChecks, Plus, UploadCloud } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { SourceReader, sourceFormat } from './IndexedPreview.jsx'
import { WorkspaceDisclosure } from './WorkspaceDisclosure.jsx'
import readinessArt from '../design/forgeai-readiness-documents.webp'

function IndexedDocuments({ sources, topics, loadPreview }) {
  return (
    <section className="workspace-documents">
      <div className="workspace-document-heading">
        <h3>Indexed documents</h3><span>{sources.length} {sources.length === 1 ? 'file' : 'files'}</span>
      </div>
      <ul className="workspace-row-list" aria-label="Indexed source documents">
        {sources.map((source) => {
          const { id, path, kind } = source
          const coveredTopics = topics.filter(({ status, evidence }) =>
            status === 'supported' && evidence?.some((entry) => entry.source_path === path))
          const description = kind === 'source_policy' ? 'Source catalogue' :
            [...new Set(coveredTopics.map(({ topic }) => topic))].slice(0, 2).join(' · ')
          const canPreview = Boolean(id && loadPreview)
          const content = <>
            <span className="workspace-file-icon"><FileText size={18} aria-hidden="true" /></span>
            <span className="workspace-file-name"><strong>{path}</strong>{description && <small>{description}</small>}</span>
            <span className="workspace-file-kind">{sourceFormat(source)}</span>
            {canPreview && <span className="workspace-file-open" aria-hidden="true">Preview <ChevronRight size={15} /></span>}
          </>
          return (
            <li key={id || path}>
              {canPreview ? (
                <SourceReader source={source} load={loadPreview}>
                  <button type="button" className="workspace-file-row" aria-label={`Preview ${path}`}>{content}</button>
                </SourceReader>
              ) : <div className="workspace-file-row">{content}</div>}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function FileChecks({ duplicates, pdfIssues, skipped }) {
  const issueCount = duplicates.length + pdfIssues.length + skipped.length
  const counts = [
    ['Duplicates skipped', duplicates.length],
    ['Pages with extraction issues', pdfIssues.length],
    ['Other skipped files', skipped.length],
  ]
  return (
    <WorkspaceDisclosure className="workspace-file-checks" icon={ListChecks} label="File checks"
      meta={issueCount ? `${issueCount} to review` : 'No issues'}>
      <div className="workspace-file-check-details">
        <dl>{counts.map(([label, count]) => <div key={label}><dt>{label}</dt><dd>{count}</dd></div>)}</dl>
        {duplicates.length > 0 && <>
          <h3>Exact duplicates</h3>
          <ul>{duplicates.map(({ path, matches }) => <li key={path}>{path} matches {matches}.</li>)}</ul>
        </>}
        {pdfIssues.length > 0 && <>
          <h3>PDF pages that need attention</h3>
          <ul>{pdfIssues.map(({ path, page, reason, action }) => (
            <li key={`${path}:${page}`}>{path}, page {page}. {reason} {action}</li>
          ))}</ul>
        </>}
        {skipped.length > 0 && <>
          <h3>Skipped inputs</h3>
          <ul>{skipped.map(({ path, reason, action }) => (
            <li key={`${path}:${reason}`}>{path}. {reason} {action}</li>
          ))}</ul>
        </>}
      </div>
    </WorkspaceDisclosure>
  )
}

function EvidenceTopics({ gaps }) {
  return (
    <div className="workspace-disclosure-group" role="group" aria-label="Topics that need evidence">
      {gaps.map(({ topic, reason, evidence_requested }) => (
        <WorkspaceDisclosure key={topic} className="coverage-item" icon={FileQuestionMark} label={topic}>
          <div className="coverage-guidance">
            {reason && <p>{reason}</p>}
            {evidence_requested && <div><h4>What to add</h4><p>{evidence_requested}</p></div>}
            {!reason && !evidence_requested && <p>Add a source that covers this topic.</p>}
          </div>
        </WorkspaceDisclosure>
      ))}
    </div>
  )
}

export function DocumentReadiness({ report, sources = [], topics = [], onUpdate, updatingDisabled, loadPreview, embedded = false }) {
  const {
    coverage_reviewed: coverageReviewed, usable_files: usableFiles,
    duplicate_files: duplicates = [], pdf_page_issues: pdfIssues = [], skipped_inputs: skipped = [],
  } = report || {}
  const gaps = report?.topic_gaps ?? topics.filter(({ status }) => status === 'unsupported')
  const gap = gaps.length === 1 ? gaps[0] : null
  const hasGaps = gaps.length > 0
  const noSources = sources.length === 0 && usableFiles === 0

  return (
    <section className="source-readiness" aria-labelledby={embedded ? undefined : 'readiness-heading'}>
      {!embedded && <div className="workspace-page-heading">
        <div>
          <h2 id="readiness-heading" tabIndex={-1}>Sources</h2>
          <p>Manage the files this agent uses to answer questions.</p>
        </div>
        {onUpdate && <Button className="workspace-update-sources" type="button" onClick={onUpdate} disabled={updatingDisabled}>
          <Plus aria-hidden="true" />Update sources
        </Button>}
      </div>}
      {!embedded && noSources && !hasGaps ? <div className="workspace-pane-empty">
        <img src={readinessArt} width="105" height="91" alt="" />
        <h3>{onUpdate ? 'Add your first source' : 'No indexed source documents'}</h3>
        <p>{onUpdate ? 'Upload policies, reference files, or a catalogue to give the agent something to cite.'
          : 'The recorded build did not index any files.'}</p>
        {onUpdate && <Button type="button" onClick={onUpdate} disabled={updatingDisabled}>
          <UploadCloud aria-hidden="true" />Choose files
        </Button>}
      </div> : (hasGaps || coverageReviewed) && <section className="workspace-coverage">
        <div className="coverage-summary">
          <div>
            <span className="coverage-status">
              {hasGaps ? <CircleAlert aria-hidden="true" /> : <CircleCheck aria-hidden="true" />}
              {gap ? 'Evidence needed' : hasGaps ? 'Source coverage' : 'Coverage reviewed'}
            </span>
            <h3>{gap?.topic ?? (hasGaps ? `${gaps.length} topics need evidence` : 'No evidence gaps flagged')}</h3>
            {gap && <p>{gap.evidence_requested || gap.reason}</p>}
            {!hasGaps && <p>The coverage review found supporting evidence for the topics in this brief.</p>}
            {hasGaps && onUpdate && <button type="button" className="workspace-coverage-action"
              onClick={onUpdate} disabled={updatingDisabled}>
              {gap && /branch.*(?:hours|schedule)/i.test(gap.topic) ? 'Add branch schedule' : 'Add supporting source'}
              <ArrowRight size={15} aria-hidden="true" />
            </button>}
          </div>
          {!embedded && <img src={readinessArt} width={131} height={120} alt="" />}
        </div>
        {gaps.length > 1 && <EvidenceTopics gaps={gaps} />}
      </section>}
      {sources.length > 0 && <IndexedDocuments sources={sources} topics={topics} loadPreview={loadPreview} />}
      {Number.isInteger(usableFiles) && !sources.length && (embedded || !noSources || hasGaps) &&
        <p>{usableFiles} {usableFiles === 1 ? 'file' : 'files'} usable for indexing.</p>}
      {!report && !sources.length && !hasGaps && <p>Source details are unavailable for this run.</p>}
      {report && <FileChecks duplicates={duplicates} pdfIssues={pdfIssues} skipped={skipped} />}
      {report && !coverageReviewed && <p>Coverage of the requested topics has yet to be reviewed.</p>}
    </section>
  )
}
