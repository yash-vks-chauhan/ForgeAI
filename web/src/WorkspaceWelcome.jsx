import { ArrowRight, ArrowUpRight, BookOpen, ChevronRight, FileText, Package } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Mark } from './Brand.jsx'
import { LoadingStatus, SkeletonBlock, SkeletonLines } from './LoadingSkeleton.jsx'
import { publicSamples } from './public-samples.js'
import { CitedSource } from './SampleSource.jsx'

const samples = [
  { key: 'paperbridge', Icon: BookOpen, description: 'Check answers against library policies.' },
  { key: 'spares', Icon: Package, description: 'Compare quotes across catalogue revisions.' },
]

// The two groups follow the same contours as the approved workspace preview.
function waveGroup(top, start, delta, amplitude, count) {
  return Array.from({ length: count }, (_, index) => {
    const fraction = index / (count - 1)
    const k = fraction * delta
    const d = `M -60 ${start + k * .46} C 98 ${top - k * .64} 222 ${start + amplitude - k * 1.35} 368 ${start + k * .72}
      S 580 ${top + k * .8} 725 ${start + k * .4 - amplitude * .5}
      S 946 ${top + 34 + k * .9} 1080 ${start + amplitude * .26 - k * .41}`
    return <path key={index} d={d} opacity={.032 + .26 * (1 - fraction) ** 2.6} />
  })
}

const welcomeWaves = <svg className="welcome-waves" aria-hidden="true" viewBox="0 0 1000 415"
  preserveAspectRatio="none" fill="none" stroke="currentColor">
  <g className="welcome-glow">
    <path d="M -80 260 Q 94 45 284 241 T 651 232 T 1080 230" strokeWidth="82" opacity=".13" />
    <path d="M -80 205 C 182 40 228 363 475 238 S 902 50 1070 225" strokeWidth="38" opacity=".16" />
  </g>
  <g strokeWidth=".63">{waveGroup(35, 199, 133, 70, 31)}</g>
  <g strokeWidth=".65" opacity=".63">{waveGroup(286, 187, 176, -62, 27)}</g>
</svg>

export function WorkspaceWelcome({ onSample, onBuild, requiresSignIn, loading, canBuild }) {
  return <div className="first-look workspace-welcome">
    <section className="fl-hero">
      {welcomeWaves}
      <div className="fl-copy">
        <div className="fl-mark"><Mark size={29} /></div>
        <h2>Build an agent from your documents.</h2>
        <p>Start with a brief and your files. Test answers and open the sources behind them.</p>
        <div className="fl-actions">
          <Button onClick={onBuild} disabled={!canBuild}>{requiresSignIn ? 'Sign in to build' : 'Build an agent'} <ArrowRight /></Button>
          <Button variant="outline" onClick={() => onSample()}>Try a sample</Button>
        </div>
      </div>
      {loading ? <div className="fl-demo fl-demo-skeleton" aria-busy="true" data-loading="workspace">
        <LoadingStatus>Opening your workspace…</LoadingStatus>
        <div className="fl-demo-top">
          <SkeletonBlock width="16px" height="16px" radius="5px" />
          <SkeletonLines widths={[42]} />
        </div>
        <div className="fl-thread">
          <SkeletonBlock className="fl-skeleton-question" width="77%" height="24px" radius="10px" />
          <div className="fl-skeleton-reply"><Mark size={23} /><SkeletonLines widths={[92, 75]} /></div>
          <SkeletonBlock className="fl-citation" width="82px" height="22px" radius="7px" />
        </div>
        <div className="fl-demo-foot" />
      </div> : <article className="fl-demo forge-reveal" aria-label="Paperbridge Library sample">
        <div className="fl-demo-top">
          <BookOpen size={16} aria-hidden="true" /><strong>Paperbridge Library</strong>
        </div>
        <div className="fl-thread">
          <p className="fl-question">Where can I return books and activity kits?</p>
          <div className="fl-reply"><Mark size={23} /><p>Return books at <strong>any branch</strong>. Return kits to the desk at <strong>the branch that lent them</strong>.</p></div>
        </div>
        <div className="fl-demo-foot">
          <CitedSource item={publicSamples.paperbridge.cases[0].sources[0]}>
            <Button className="fl-citation" size="xs" variant="outline">
              <FileText aria-hidden="true" />borrowing.md<ChevronRight aria-hidden="true" />
            </Button>
          </CitedSource>
          <Button size="xs" variant="ghost" onClick={() => onSample('paperbridge')}>
            Explore this answer<ArrowRight aria-hidden="true" />
          </Button>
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
