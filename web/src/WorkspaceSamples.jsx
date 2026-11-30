import { ArrowRight, BookOpen, ChevronRight, CircleAlert, CircleCheck, CircleHelp, Package } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { Mark } from './Brand.jsx'
import { publicSamples } from './public-samples.js'
import { AnswerReferences, SampleEvidence } from './SampleEvidence.jsx'
import { WorkspaceIntroBackdrop } from './WorkspaceIntroBackdrop.jsx'
import './public-sample.css'

const samples = [
  { key: 'paperbridge', Icon: BookOpen },
  { key: 'spares', Icon: Package },
]

export function WorkspaceSamples({ selection, onSelectionChange, onBuild, requiresSignIn }) {
  const { agent: selected, index } = selection
  const example = publicSamples[selected]
  const answer = example.cases[index] ?? example.cases[0]
  const gap = !answer.sources.length
  const clarification = answer.id === 'overlap'
  const Status = gap ? CircleAlert : clarification ? CircleHelp : CircleCheck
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
        <TabsList variant="line" className="sample-agents" aria-label="Example agents">
          {samples.map(({ key, Icon }) => <TabsTrigger key={key} value={key}><Icon />{publicSamples[key].title}</TabsTrigger>)}
        </TabsList>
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
          <article className="fl-answer" aria-label="Agent answer">
            <div key={answer.id} className="fl-in">
              <div className="fl-answer-heading">
                <div className="fl-answer-agent"><Mark size={21} /><h3>Agent answer</h3></div>
                <span className="fl-answer-status"><Status />{gap ? 'Evidence missing' : clarification ? 'Clarification needed' : answer.sources.length === 1 ? 'Source cited' : 'Sources cited'}</span>
              </div>
              <div aria-live="polite" aria-atomic="true">
                <p className="sample-reply">{answer.reply}</p>
                {!gap && answer.followUp && <p className="fl-follow-up">{answer.followUp}</p>}
              </div>
              <AnswerReferences sources={answer.sources} />
            </div>
          </article>
          <SampleEvidence answer={answer} />
        </TabsContent>
      </Tabs>
    </section>
    <div className="fl-footer">
      <div><strong>Ready to try your own documents?</strong><p>{requiresSignIn ? 'Sign in to build an agent and test it in your workspace.' : 'Build an agent and test it in your workspace.'}</p></div>
      <Button variant="outline" onClick={onBuild}>{requiresSignIn ? 'Sign in to build' : 'Build an agent'} <ArrowRight /></Button>
    </div>
  </div>
}
