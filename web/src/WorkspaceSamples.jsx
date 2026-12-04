import { ArrowRight, BookOpen, ChevronRight, Package } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { MotionTabs } from './MotionTabs.jsx'
import { Tabs, TabsContent, TabsTrigger } from '@/components/ui/tabs'
import { Mark } from './Brand.jsx'
import { publicSamples } from './public-samples.js'
import { LoadingStatus, SkeletonLines } from './LoadingSkeleton.jsx'
import { deferView } from './deferred-view.jsx'
import { WorkspaceIntroBackdrop } from './WorkspaceIntroBackdrop.jsx'
import './public-sample.css'

const samples = [
  { key: 'paperbridge', Icon: BookOpen },
  { key: 'spares', Icon: Package },
]

const SampleAnswer = deferView(() => import('./SampleEvidence.jsx').then(module => module.WorkspaceSampleAnswer))

export function WorkspaceSamples({ selection, onSelectionChange, onBuild, requiresSignIn }) {
  const { agent: selected, index } = selection
  const example = publicSamples[selected]
  const answer = example.cases[index] ?? example.cases[0]
  return <div className="first-look">
    <section className="fl-sample-intro" aria-labelledby="fl-sample-title">
      <WorkspaceIntroBackdrop compact />
      <div className="fl-copy">
        <h2 id="fl-sample-title">See how an agent answers.</h2>
        <p>Explore a recorded answer, then open a citation to check its source.</p>
      </div>
    </section>
    <section className="sample-panel fl-sample-board" aria-label="Sample agents">
      <Tabs value={selected} onValueChange={(agent) => onSelectionChange({ agent, index: 0 })}>
        <MotionTabs className="sample-agents" aria-label="Example agents">
          {samples.map(({ key, Icon }) => <TabsTrigger key={key} value={key}><Icon />{publicSamples[key].title}</TabsTrigger>)}
        </MotionTabs>
        <TabsContent value={selected} className="fl-sample-grid">
          <div className="sample-cases fl-cases" role="group" aria-label={selected === 'spares' ? 'Catalogue versions' : 'Sample questions'}>
            <h3>{selected === 'spares' ? 'Catalogue versions' : 'Questions'}</h3>
            {selected === 'spares' && <p>Quote 3 units of SP-042.</p>}
            {example.cases.map((item, position) =>
              <button type="button" key={item.id} aria-pressed={answer.id === item.id} onClick={() => onSelectionChange({ agent: selected, index: position })}>
                {item.label}<ChevronRight />
              </button>
            )}
          </div>
          <SampleAnswer answer={answer} fallback={<>
            <article className="fl-answer sample-loading-answer" aria-label="Agent answer" aria-busy="true">
              <div className="fl-answer-agent"><Mark size={21} /><h3>Agent answer</h3></div>
              <LoadingStatus>Opening the sample answer and citations…</LoadingStatus>
              <SkeletonLines widths={[94, 88, 64]} />
            </article>
            <section className="fl-evidence sample-loading-source" aria-label="Sources" aria-busy="true">
              <h3>Sources</h3>
              <div className="fl-source-card"><SkeletonLines widths={[57, 86, 69]} /></div>
            </section>
          </>} unavailable={<>
            <article className="fl-answer" aria-label="Agent answer"><h3>Agent answer</h3><p className="sample-reply">{answer.reply}</p></article>
            <section className="fl-evidence" aria-label="Sources"><h3>Sources</h3>
              {answer.sources.length > 0 ? answer.sources.map(source => <div key={source.file} className="sample-source"><strong>{source.file}</strong><blockquote>{source.excerpt}</blockquote></div>)
                : <p className="sample-note">{answer.followUp}</p>}
            </section>
          </>} />
        </TabsContent>
      </Tabs>
    </section>
    <div className="fl-footer">
      <div><strong>Ready to try your own documents?</strong><p>{requiresSignIn ? 'Sign in to build an agent and test it in your workspace.' : 'Build an agent and test it in your workspace.'}</p></div>
      <Button variant="outline" onClick={onBuild}>{requiresSignIn ? 'Sign in to build' : 'Build an agent'} <ArrowRight /></Button>
    </div>
  </div>
}
