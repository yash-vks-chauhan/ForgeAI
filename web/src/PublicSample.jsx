import { BookOpen, Package, FileText } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader } from '@/components/ui/card'
import { DropdownMenu, DropdownMenuContent, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { ThreadsBackdrop } from './backdrops.jsx'
import { publicSamples } from './public-samples.js'

const publicExamples = [
  { key: 'paperbridge', short: 'Library', icon: BookOpen, ...publicSamples.paperbridge },
  { key: 'spares', short: 'Ship spares', icon: Package, ...publicSamples.spares },
]

function SourceExcerpt({ source }) {
  return (
    <div className="evidence-area">
      <p className="evidence-file"><FileText size={13} aria-hidden="true" /><span className="font-medium">{source.file}</span><span className="muted-copy text-xs">{source.location}</span></p>
      <blockquote className="evidence-copy">{source.excerpt}</blockquote>
    </div>
  )
}

export function PublicSample({ dark }) {
  const [selectedExample, setExample] = useState(publicExamples[0].key)
  const [selectedQuestion, setQuestion] = useState(0)
  const example = publicExamples.find(item => item.key === selectedExample)
  const answer = example.cases[selectedQuestion]
  const Icon = example.icon

  return (
    <section className="proof-stage" id="forge-example" aria-label="Try a public example">
      <ThreadsBackdrop dark={dark} />
      <Tabs value={selectedExample} onValueChange={value => { setExample(value); setQuestion(0) }}>
        <Card className="proof-card">
          <CardHeader className="proof-header">
            <div className="proof-title">
              <span className="proof-logo-icon"><Icon size={16} aria-hidden="true" /></span>
              <div><h2>{example.title}</h2><p>Sample agent</p></div>
            </div>
            <TabsList className="proof-picker" aria-label="Example agents">
              {publicExamples.map(item => <TabsTrigger key={item.key} value={item.key}>{item.short}</TabsTrigger>)}
            </TabsList>
          </CardHeader>
          <CardContent className="p-0">
            <TabsContent value={selectedExample} className="proof-content">
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button className="proof-question" type="button" variant="outline" aria-label={`Change ${selectedExample === "spares" ? "catalogue version" : "question"}. ${answer.label}`}>
                    <span>{answer.label}</span><span aria-hidden="true">Change</span>
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent className="proof-question-menu" align="start">
                  <DropdownMenuRadioGroup value={String(selectedQuestion)} onValueChange={value => setQuestion(Number(value))}>
                    {example.cases.map((item, index) => <DropdownMenuRadioItem key={item.id} value={String(index)}>{item.label}</DropdownMenuRadioItem>)}
                  </DropdownMenuRadioGroup>
                </DropdownMenuContent>
              </DropdownMenu>
              <div className="proof-result" aria-live="polite">
                <article>
                  <h3 className="small-heading">Agent answer</h3>
                  <p className="answer-copy">{answer.reply}</p>
                  {answer.sources.length > 0 && answer.followUp && <p className="proof-next">{answer.followUp}</p>}
                </article>
                <article className="proof-evidence">
                  <h3 className="small-heading">{answer.sources.length ? "Supporting source" : "Evidence needed"}</h3>
                  {answer.sources.length ? answer.sources.map((source,i) => <SourceExcerpt key={source.file + i} source={source} />) : <p className="proof-next">{answer.followUp ?? "The supplied documents leave this question open."}</p>}
                </article>
              </div>
            </TabsContent>
          </CardContent>
        </Card>
      </Tabs>
    </section>
  )
}

export function Landing({ access, canBuild, openExample, dark }) {
  return (
    <main className="forge-content forge-landing">
      <div className="landing-showcase">
        <section className="forge-intro" aria-labelledby="forge-headline">
          <h1 id="forge-headline">Turn documents <span>into AI agents.</span></h1>
          <p>Add a brief and source files. Test the agent, then open the evidence behind its answers.</p>
          <div className="forge-ctas">
            <Button type="button" size="lg" onClick={access} disabled={!canBuild}>Build an agent</Button>
            <Button type="button" size="lg" variant="outline" onClick={openExample}>Try an example</Button>
          </div>
        </section>
        <PublicSample dark={dark} />
      </div>
      <section className="how-strip" id="forge-how" aria-label="How it works">
        <div><h2>Add a brief and sources</h2><p>Tell the agent what to do and give it the files to use.</p></div>
        <div><h2>Review the build</h2><p>See what passed and which policies need evidence.</p></div>
        <div><h2>Test it in chat</h2><p>Open a citation and compare it with the answer.</p></div>
      </section>
    </main>
  )
}
