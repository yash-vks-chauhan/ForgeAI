import { ChevronRight, CircleAlert, CircleCheck, CircleHelp, FileText } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { SourceReader, sourceFormat } from './IndexedPreview.jsx'
import { Mark } from './Brand.jsx'
import borrowing from '../../examples/library/docs/borrowing.md?raw'
import purchasing from '../../examples/ship-spares/docs/purchasing-policy.md?raw'
import catalogueR1 from '../../examples/ship-spares/docs/saltmere-r1.csv?raw'
import catalogueR2 from '../../examples/ship-spares/docs/saltmere-r2.csv?raw'

const documents = {
  'borrowing.md': borrowing,
  'purchasing-policy.md': purchasing,
  'saltmere-r1.csv': catalogueR1,
  'saltmere-r2.csv': catalogueR2,
}

async function loadSampleDocument(path) {
  const text = documents[path]
  if (!text) throw new Error('The document is unavailable in the sample.')
  return { text, truncated: false }
}

function CitedSource({ item, children }) {
  const source = { id: item.file, path: item.file }
  const citation = { locator: item.location, excerpt: item.excerpt }
  return <SourceReader source={source} citation={citation} load={loadSampleDocument} initialView="excerpt">
    {children}
  </SourceReader>
}

function AnswerReferences({ sources }) {
  if (!sources.length) return null
  return <div className="fl-refs" role="group" aria-label="Answer citations">
    <span>Open citation</span>
    {sources.map((item, index) => <CitedSource item={item} key={item.file}>
      <Button type="button" size="xs" variant="outline" className="fl-ref-button"
        aria-label={`Open citation ${index + 1}: ${item.file}`}>
        {index + 1}
      </Button>
    </CitedSource>)}
  </div>
}

function EvidenceCard({ item, number }) {
  return <CitedSource item={item}>
    <button type="button" className="fl-source-card" aria-label={`Preview source ${number}: ${item.file}`}>
      <span className="fl-source-top">
        <span className="fl-source-number">{number}</span>
        <span className="fl-source-name">
          <strong>{item.file}</strong>
          <small>{sourceFormat({ path: item.file })} · {item.location}</small>
        </span>
        <ChevronRight aria-hidden="true" />
      </span>
      <span className="fl-source-excerpt">{item.excerpt}</span>
    </button>
  </CitedSource>
}

function SampleEvidence({ answer }) {
  const gap = answer.sources.length === 0
  return <section className="fl-evidence" aria-label={gap ? 'Evidence needed' : 'Supporting sources'}>
    <div className="fl-in" key={answer.id}>
      <div className="fl-evidence-heading">
        <h3>{gap ? 'Evidence needed' : 'Sources'}</h3>
        {!gap && <span>{answer.sources.length} {answer.sources.length === 1 ? 'citation' : 'citations'}</span>}
      </div>
      {gap ? <div className="fl-evidence-gap">
        <CircleAlert aria-hidden="true" />
        <div><strong>Branch opening hours</strong><p>{answer.followUp}</p></div>
      </div> : <ol className="fl-source-list">
        {answer.sources.map((item, index) =>
          <li key={item.file}><EvidenceCard item={item} number={index + 1} /></li>
        )}
      </ol>}
    </div>
  </section>
}

export function WorkspaceSampleAnswer({ answer }) {
  const gap = answer.sources.length === 0
  const clarification = answer.id === 'overlap'
  const Status = gap ? CircleAlert : clarification ? CircleHelp : CircleCheck
  return <>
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
  </>
}
