import { CircleCheck, CircleMinus, CircleX } from 'lucide-react'
import { TabsContent } from '@/components/ui/tabs'

export function SkeletonBlock({ width = '100%', height = '9px', radius = '4px', className = '' }) {
  return <span aria-hidden="true" className={`skeleton-block ${className}`}
    style={{ '--skeleton-width': width, '--skeleton-height': height, '--skeleton-radius': radius }} />
}

export function SkeletonLines({ widths, className = '' }) {
  return <div aria-hidden="true" className={`skeleton-lines ${className}`}>
    {widths.map((width, index) => <SkeletonBlock key={index} width={`${width}%`} />)}
  </div>
}

export function LoadingStatus({ children }) {
  return <span className="sr-only" role="status">{children}</span>
}

export function DocumentSkeleton({ label }) {
  return <div className="document-skeleton" aria-busy="true">
    <LoadingStatus>{label}</LoadingStatus>
    <SkeletonBlock width="32%" height="10px" />
    <SkeletonLines widths={[88, 94, 69]} />
    <SkeletonLines widths={[83, 55]} />
  </div>
}

function SourceRowsSkeleton() {
  return <ul className="workspace-row-list" aria-hidden="true">
    {[[47, 65], [39, 56]].map(widths => <li key={widths[0]} className="workspace-file-row">
      <SkeletonBlock width="33px" height="33px" radius="8px" />
      <SkeletonLines className="skeleton-row-copy" widths={widths} />
    </li>)}
  </ul>
}

function CoverageSkeleton() {
  return <div className="workspace-coverage" aria-hidden="true">
    <div className="coverage-summary">
      <SkeletonLines className="skeleton-row-copy" widths={[34, 55, 66, 58]} />
      <SkeletonBlock width="min(18vw, 80px)" height="clamp(51px, 10vw, 73px)" radius="12px" className="coverage-skeleton-art" />
    </div>
  </div>
}

const resultTotals = [['Passed', CircleCheck], ['Failed', CircleX], ['Unscored', CircleMinus]]

export function AgentPaneSkeleton({ view }) {
  const sources = view === 'sources'
  return <TabsContent value={view} className="workspace-pane" data-loading={view} aria-busy="true">
    <section className={sources ? 'source-readiness' : 'results-page'}>
    <LoadingStatus>{sources ? 'Loading source documents…' : 'Loading build results…'}</LoadingStatus>
    <div className="workspace-page-heading">
      <div><h2>{sources ? 'Sources' : 'Build results'}</h2>
        {sources ? <p>Manage the files this agent uses to answer questions.</p> : <SkeletonBlock className="skeleton-heading-line" width="152px" />}</div>
    </div>
    {sources ? <>
      <CoverageSkeleton />
      <div className="workspace-documents">
        <div className="workspace-document-heading"><h3>Indexed documents</h3><SkeletonBlock width="27px" /></div>
        <SourceRowsSkeleton />
      </div>
      <div className="loading-file-check"><span>File checks</span><SkeletonBlock width="41px" /></div>
    </> : <>
      <section className="workspace-results-summary" aria-label="Evaluation summary">
        <dl className="result-summary">
          {resultTotals.map(([label, Icon]) => <div className="result-total" key={label}>
            <dt><Icon aria-hidden="true" />{label}</dt><dd><SkeletonBlock width="32px" height="19px" /></dd>
          </div>)}
        </dl>
      </section>
      <div className="results-filter-row"><h3>Evaluation checks</h3>
        <div className="loading-result-controls" aria-hidden="true">
          <SkeletonBlock width="85px" height="23px" radius="7px" />
          <SkeletonBlock width="56px" /><SkeletonBlock width="44px" /><SkeletonBlock width="48px" />
        </div>
      </div>
      <ul className="workspace-row-list" aria-hidden="true">
        {[61, 55, 47].map(width => <li key={width} className="result-case-trigger">
          <span className="result-badge"><SkeletonBlock width="52px" /></span>
          <SkeletonLines className="result-case-title" widths={[width, 23]} />
        </li>)}
      </ul>
    </>}
    </section>
  </TabsContent>
}

export function HistorySkeleton() {
  return <div className="history-skeleton" aria-busy="true">
    <LoadingStatus>Loading saved agents and chats…</LoadingStatus>
    <SkeletonBlock width="55%" height="10px" />
    <div className="history-skeleton-branch"><SkeletonBlock width="68%" /><SkeletonBlock width="54%" /></div>
    <SkeletonBlock width="43%" height="10px" />
  </div>
}
