import { BookOpen, ChevronRight, FileText, Package } from 'lucide-react'
import { useState } from 'react'
import { MotionTabs } from './MotionTabs.jsx'
import { Tabs, TabsContent, TabsTrigger } from '@/components/ui/tabs'
import { publicSamples } from './public-samples.js'
import './public-sample.css'

const publicExamples = [
  { key: 'paperbridge', Icon: BookOpen, ...publicSamples.paperbridge },
  { key: 'spares', Icon: Package, ...publicSamples.spares },
]

function SourceExcerpt({ source }) {
  return (
    <div className="sample-source">
      <p><FileText size={14} aria-hidden="true" /><strong>{source.file}</strong><span>{source.location}</span></p>
      <blockquote>{source.excerpt}</blockquote>
    </div>
  )
}

export function PublicSample() {
  const [selectedExample, setExample] = useState(publicExamples[0].key)
  const [selectedQuestion, setQuestion] = useState(0)
  const example = publicExamples.find(item => item.key === selectedExample)
  const answer = example.cases[selectedQuestion]
  const catalogue = selectedExample === 'spares'

  return (
    <section className="sample-panel" aria-label="Sample agents">
      <Tabs value={selectedExample} onValueChange={value => { setExample(value); setQuestion(0) }}>
        <MotionTabs className="sample-agents" aria-label="Example agents">
          {publicExamples.map(({ key, title, Icon }) => (
            <TabsTrigger key={key} value={key}><Icon aria-hidden="true" />{title}</TabsTrigger>
          ))}
        </MotionTabs>
        <TabsContent value={selectedExample} className="sample-body">
          <div className="sample-cases" role="group" aria-label={catalogue ? 'Catalogue versions' : 'Sample questions'}>
            <h3>{catalogue ? 'Catalogue versions' : 'Questions'}</h3>
            {catalogue && <p>Quote 3 units of SP-042.</p>}
            {example.cases.map((item, index) => (
              <button key={item.id} type="button" aria-pressed={index === selectedQuestion}
                onClick={() => setQuestion(index)}>
                {item.label}<ChevronRight size={14} aria-hidden="true" />
              </button>
            ))}
          </div>
          <article className="sample-response" aria-live="polite" aria-atomic="true">
            <div className="sample-response-content" key={answer.id}>
              <h3>Agent answer</h3>
              <p className="sample-reply">{answer.reply}</p>
              {answer.sources.length > 0 && answer.followUp && <p className="sample-note">{answer.followUp}</p>}
              <section className="sample-evidence" aria-label={answer.sources.length ? 'Supporting sources' : 'Evidence needed'}>
                <h3>{answer.sources.length ? 'Sources' : 'Evidence needed'}</h3>
                {answer.sources.length > 0
                  ? answer.sources.map(source => <SourceExcerpt key={source.file} source={source} />)
                  : <p className="sample-note">{answer.followUp}</p>}
              </section>
            </div>
          </article>
        </TabsContent>
      </Tabs>
    </section>
  )
}
