import { ArrowRight, ArrowUpRight, BookOpen, CircleCheck, FileText, Package } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Mark } from './Brand.jsx'
import { publicSamples } from './public-samples.js'
import { WorkspaceIntroBackdrop } from './WorkspaceIntroBackdrop.jsx'

const samples = [
  { key: 'paperbridge', Icon: BookOpen, description: 'Get answers from library policies and spot missing evidence.' },
  { key: 'spares', Icon: Package, description: 'Compare quotes across catalogue revisions and see what changes.' },
]

export function WorkspaceWelcome({ onSample, onBuild, requiresSignIn }) {
  return <div className="first-look">
    <section className="fl-hero">
      <WorkspaceIntroBackdrop />
      <div className="fl-copy">
        <div className="fl-mark"><Mark size={36} /></div>
        <h2>Build an agent from your documents.</h2>
        <p>Start with a brief and your source files. Test the agent’s answers and see exactly where they came from.</p>
        <div className="fl-actions">
          <Button onClick={onBuild}>{requiresSignIn ? 'Sign in to build' : 'Build an agent'} <ArrowRight /></Button>
          <Button variant="outline" onClick={() => onSample()}>Try a sample</Button>
        </div>
      </div>
      <article className="fl-demo" aria-label="Paperbridge Library sample">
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
      </article>
    </section>
    <section className="fl-examples" aria-labelledby="fl-examples-title">
      <div className="fl-section-head"><h3 id="fl-examples-title">Explore example agents</h3><span>No account needed</span></div>
      <div className="fl-example-grid">{samples.map(({ key, Icon, description }) =>
        <button type="button" key={key} className="fl-example" onClick={() => onSample(key)}>
          <span className="workspace-identity-icon"><Icon /></span>
          <span><strong>{publicSamples[key].title}</strong><small>{description}</small></span>
          <ArrowUpRight className="fl-example-arrow" />
        </button>
      )}</div>
    </section>
  </div>
}

export function WorkspaceWelcomeLoading() {
  return <div className="first-look"><section className="fl-hero">
    <WorkspaceIntroBackdrop />
    <div className="fl-copy">
      <div className="fl-mark"><Mark size={36} /></div>
      <h2>Opening your workspace</h2>
      <p role="status">Checking your session and getting your agents ready.</p>
      <div className="fl-dots" aria-hidden="true"><i /><i /><i /></div>
    </div>
    <div className="fl-demo fl-sketch" aria-hidden="true"><i /><i /><i /><i /><i /></div>
  </section></div>
}
