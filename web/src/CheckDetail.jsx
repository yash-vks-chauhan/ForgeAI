import { useState } from 'react'
import { ArrowRight, ChevronDown, FileText, ListChecks } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DialogClose } from '@/components/ui/dialog'
import { DocumentText, SourceReader } from './IndexedPreview.jsx'
import { WorkspaceDisclosure } from './WorkspaceDisclosure.jsx'
import { useSheetResize } from './WorkspaceDetailPanel.jsx'

const nextSteps = {
  retrieval_miss: 'Check that the source contains the required passage, then update the sources and replay this case.',
  prompt_defect: 'Review the expected behavior and the recorded reply. Test the question again after updating the brief.',
  hallucination: 'Compare the reply with the quoted source. Verify the missing evidence before using this answer.',
  wrong_refusal: 'Check the scope and refusal rules in the brief, then test the question again.',
  tool_defect: 'Review the recorded tool checks and verify the catalogue row or calculation inputs.',
}

function CheckExcerpt({ source }) {
  const [expanded, setExpanded] = useState(false)
  const resize = useSheetResize()
  const canExpand = source.text.length > 380
  const passage = canExpand && !expanded ? source.text.slice(0, 300).replace(/\s+\S*$/, '') + '…' : source.text
  return <blockquote>
    {source.locator && <strong>{source.locator}</strong>}
    {/\.md$/i.test(source.source_path) ? <DocumentText name={source.source_path} text={passage} /> : passage}
    {canExpand && <button type="button" className="detail-link" aria-expanded={expanded} onClick={event => {
      resize(event.currentTarget)
      setExpanded(!expanded)
    }}>
      {expanded ? 'Show less' : 'Show full excerpt'}<ChevronDown size={14} aria-hidden="true" />
    </button>}
  </blockquote>
}

export function CheckDetail({ row, label, icon: Icon, expectation, indexedSources, loadPreview, onSources }) {
  const evidence = row.trace?.evidence ?? []
  const cited = new Set(row.response?.citations ?? [])
  const sources = evidence.filter(source => cited.has(source.chunk_id))
  const expected = { answer: 'Answer from the supplied sources', refuse: 'Refuse the request', clarify: 'Ask a clarifying question' }
  const step = nextSteps[row.failure] ?? (row.outcome === 'unscored'
    ? 'Replay the check to obtain a verdict.' : 'Review the expected behavior and the recorded reply before replaying this case.')
  const toolChecks = row.tool_behavior?.checks?.filter(check => !check.passed) ?? []
  const declined = row.response?.status === 'refuse' && row.outcome === 'pass'
  return <div className="check-detail forge-reveal">
    <span className="check-outcome"><Icon size={16} aria-hidden="true" />{label}{declined && ' · Correctly declined'}</span>
    <h3 className="check-question-heading">{row.question || row.case_id}</h3>
    <div className="check-answer"><h4>Recorded answer</h4><p>{row.response?.text || 'No reply was recorded.'}</p></div>
    {row.reason && <p className="check-reason">{row.reason}</p>}
    {row.outcome !== 'pass' && <section className="detail-note"><h4>Next step</h4><p>{step}</p></section>}
    {toolChecks.length > 0 && <ul className="detail-list">{toolChecks.map((check, index) => <li key={index}>{check.detail}</li>)}</ul>}
    {sources.map(source => {
      const indexed = indexedSources.find(({ path }) => path === source.source_path)
      return <section className="check-evidence" key={source.chunk_id}>
        <div><FileText size={15} aria-hidden="true" /><strong>{source.source_path}</strong>
          {indexed?.id && loadPreview && <SourceReader source={indexed} sources={indexedSources} load={loadPreview}
            backLabel="Back to check" citation={{ locator: source.locator, excerpt: source.text }}>
            <button type="button" className="detail-link">Open document <ArrowRight size={13} aria-hidden="true" /></button>
          </SourceReader>}
        </div>
        <CheckExcerpt source={source} />
      </section>
    })}
    {onSources && (row.failure === 'retrieval_miss' || declined) && <DialogClose asChild>
      <Button type="button" size="sm" variant="outline" onClick={onSources}>Review sources <ArrowRight aria-hidden="true" /></Button>
    </DialogClose>}
    <WorkspaceDisclosure className="check-expectation" icon={ListChecks} label="Expected behavior">
      <p>{expectation ?? expected[row.expected_status] ?? 'See the run report'}</p>
    </WorkspaceDisclosure>
  </div>
}
