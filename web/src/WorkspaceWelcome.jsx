import { ArrowRight, ArrowUpRight, BookOpen, CircleCheck, FileText, Package } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Mark } from './Brand.jsx'
import { LoadingStatus, SkeletonBlock, SkeletonLines } from './LoadingSkeleton.jsx'
import { publicSamples } from './public-samples.js'
import { WorkspaceIntroBackdrop } from './WorkspaceIntroBackdrop.jsx'

const samples = [
  { key: 'paperbridge', Icon: BookOpen, description: 'Get answers from library policies and spot missing evidence.' },
  { key: 'spares', Icon: Package, description: 'Compare quotes across catalogue revisions and see what changes.' },
]

export function WorkspaceWelcome({ onSample, onBuild, requiresSignIn, loading, canBuild }) {
  return <div className="first-look">
    <section className="fl-hero">
      <WorkspaceIntroBackdrop />
      <div className="fl-copy">
        <div className="fl-mark"><Mark size={36} /></div>
        <h2>Build an agent from your documents.</h2>
        <p>Start with a brief and your source files. Test the agent’s answers and see exactly where they came from.</p>
        <div className="fl-actions">
          <Button onClick={onBuild} disabled={!canBuild}>{requiresSignIn ? 'Sign in to build' : 'Build an agent'} <ArrowRight /></Button>
          <Button variant="outline" onClick={() => onSample()}>Try a sample</Button>
        </div>
      </div>
      {loading ? <div className="fl-demo fl-demo-skeleton" aria-busy="true" data-loading="workspace">
        <LoadingStatus>Opening your workspace…</LoadingStatus>
        <div className="fl-demo-top">
          <SkeletonBlock width="32px" height="32px" radius="8px" />
          <SkeletonLines widths={[42, 26]} />
        </div>
        <div className="fl-thread">
          <SkeletonBlock className="fl-skeleton-question" width="77%" height="24px" radius="10px" />
          <div className="fl-skeleton-reply"><Mark size={23} /><SkeletonLines widths={[92, 75]} /></div>
          <SkeletonBlock className="fl-citation" width="82px" height="22px" radius="7px" />
        </div>
        <div className="fl-demo-foot" />
      </div> : <article className="fl-demo forge-reveal" aria-label="Paperbridge Library sample">
        <div className="fl-demo-top">
          <span className="workspace-identity-icon"><BookOpen /></span>
          <div><strong>Paperbridge Library</strong><small>Policy assistant</small></div>
        </div>
        <div className="fl-thread">
          <p className="chat-question">Where can I return books and activity kits?</p>
          <div className="fl-reply"><Mark size={23} /><p>Return books at <strong>any branch</strong>. Return activity kits to the desk at <strong>the branch that lent them</strong>.</p></div>
          <Button className="fl-citation" size="xs" variant="outline" onClick={() => onSample('paperbridge')}><FileText />borrowing.md</Button>
        </div>
        <div className="fl-demo-foot">
          <span><CircleCheck />Source cited</span>
          <Button size="xs" variant="ghost" onClick={() => onSample('paperbridge')}>Explore this answer <ArrowRight /></Button>
        </div>
      </article>}
    </section>
    <section className="fl-examples" aria-labelledby="fl-examples-title">
      <div className="fl-section-head"><h3 id="fl-examples-title">Explore example agents</h3><span>No account needed</span></div>
      <div className="fl-example-grid" aria-busy={loading}>{samples.map(({ key, Icon, description }) =>
        loading ? <div className="fl-example fl-example-skeleton" key={key} aria-hidden="true">
          <SkeletonBlock width="33px" height="33px" radius="8px" />
          <SkeletonLines widths={[53, 82]} />
        </div> : <button type="button" key={key} className="fl-example forge-reveal" onClick={() => onSample(key)}>
          <span className="workspace-identity-icon"><Icon /></span>
          <span><strong>{publicSamples[key].title}</strong><small>{description}</small></span>
          <ArrowUpRight className="fl-example-arrow" />
        </button>
      )}</div>
    </section>
  </div>
}
