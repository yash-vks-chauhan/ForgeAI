import { ArrowRight, FileText } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DialogClose } from '@/components/ui/dialog'
import { SourceReader } from './IndexedPreview.jsx'

const nextSteps = {
  retrieval_miss: 'Check that the source contains the required passage, then update the sources and replay this case.',
  prompt_defect: 'Review the expected behavior and the recorded reply. Test the question again after updating the brief.',
  hallucination: 'Compare the reply with the quoted source. Verify the missing evidence before using this answer.',
  wrong_refusal: 'Check the scope and refusal rules in the brief, then test the question again.',
  tool_defect: 'Review the recorded tool checks and verify the catalogue row or calculation inputs.',
}

export function CheckDetail({ row, label, icon: Icon, expectation, indexedSources, loadPreview, onSources }) {
  const evidence = row.trace?.evidence ?? []
  const cited = new Set(row.response?.citations ?? [])
  const sources = evidence.filter((source) => cited.has(source.chunk_id))
  const expected = { answer: 'Answer from the supplied sources', refuse: 'Refuse the request', clarify: 'Ask a clarifying question' }
  const step = nextSteps[row.failure] ?? (row.outcome === 'unscored'
    ? 'Replay the check to obtain a verdict.' : 'Review the expected behavior and the recorded reply before replaying this case.')
  const toolChecks = row.tool_behavior?.checks?.filter((check) => !check.passed) ?? []
  return (
    <div className="result-case-details forge-reveal">
      <span className="result-badge"><Icon size={13} aria-hidden="true" />{label}</span>
      <h3 className="check-question-heading">{row.question || row.case_id}</h3>
      <dl className="result-comparison">
        <div><dt>Expected behavior</dt><dd>{expectation ?? expected[row.expected_status] ?? 'See the run report'}</dd></div>
        <div><dt>Recorded reply</dt><dd>{row.response?.text || 'No reply was recorded.'}</dd></div>
      </dl>
      {row.reason && <p className="result-note">{row.reason}</p>}
      {row.outcome !== 'pass' && <section className="result-next-step"><h4>Next step</h4><p>{step}</p></section>}
      {toolChecks.length > 0 && <ul className="detail-list">{toolChecks.map((check, index) => <li key={index}>{check.detail}</li>)}</ul>}
      {sources.length > 0 && <div className="result-evidence">
        <h4 className="small-heading">Source excerpts</h4>
        {sources.map((source) => {
          const indexed = indexedSources.find(({ path }) => path === source.source_path)
          return <div className="evidence-area" key={source.chunk_id}>
            <p className="evidence-file"><FileText size={13} aria-hidden="true" /><strong>{source.source_path}</strong><small>{source.locator}</small></p>
            <blockquote className="evidence-copy">{source.text}</blockquote>
            {indexed?.id && <SourceReader source={indexed} load={loadPreview} backLabel="Back to check"
              citation={{ locator: source.locator, excerpt: source.text }}>
              <Button type="button" variant="ghost" size="xs">View source</Button>
            </SourceReader>}
          </div>
        })}
      </div>}
      {row.failure === 'retrieval_miss' && <DialogClose asChild>
        <Button type="button" size="sm" onClick={onSources}>Review source coverage <ArrowRight aria-hidden="true" /></Button>
      </DialogClose>}
    </div>
  )
}
