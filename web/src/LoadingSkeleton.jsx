import { DetailHeading } from './WorkspaceDetailPanel.jsx'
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

export function AgentPaneSkeleton({ view }) {
  const sources = view === 'sources'
  return <TabsContent value={view} className="workspace-pane" data-loading={view} aria-busy="true">
    <section className="workspace-insights">
      <LoadingStatus>{sources ? 'Loading source documents…' : 'Loading build results…'}</LoadingStatus>
      <DetailHeading id={view + '-loading-heading'} title={sources ? 'Sources' : 'Build results'}
        results={!sources} statusIcon={null} caption={<SkeletonBlock width="90px" />} />
      <div className="detail-list-heading"><h3>{sources ? 'Documents' : 'Evaluation checks'}</h3>
        <SkeletonBlock width="84px" height="11px" />
      </div>
      <ul className="workspace-row-list" aria-hidden="true">
        {[[47, 65], [39, 56], [58, 41]].map(widths => <li key={widths[0]}>
          <div className="detail-row">
            <SkeletonBlock width="40px" height="40px" radius="12px" />
            <SkeletonLines className="skeleton-row-copy" widths={widths} />
          </div>
        </li>)}
      </ul>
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
