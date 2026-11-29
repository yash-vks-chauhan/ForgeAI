import { useLayoutEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowRight, ArrowUp, ChevronDown, CircleAlert, Copy, Files, FileText, RotateCcw, Square } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { InputGroup, InputGroupAddon, InputGroupTextarea } from '@/components/ui/input-group'
import { Mark } from './Brand.jsx'
import { GhostFibersBackdrop } from './backdrops.jsx'
import { CopyText, SourceReader } from './IndexedPreview.jsx'
import { answerWithSources, sourceLabel } from './chat-answer.js'
import { selectSuggestions, SUGGESTION_SLOTS } from './suggestion-selection.js'

function ChatCitation({ source, indexed, loadPreview }) {
  if (!source.excerpt && !indexed) return <li className="chat-source">{sourceLabel(source)}</li>
  return (
    <li className="chat-source">
      <details className="chat-source-details">
        <summary className="citation-trigger" title={sourceLabel(source)}>
          <FileText size={13} aria-hidden="true" />
          <span>{source.locator || source.name}</span>
          <ChevronDown size={12} aria-hidden="true" />
        </summary>
        <div className="chat-source-content">
          {source.locator && <small className="citation-file">{source.name}</small>}
          {source.excerpt && <blockquote className="chat-source-excerpt">{source.excerpt}</blockquote>}
          {source.excerpt_truncated && <small>The source continues beyond this preview.</small>}
          <div className="chat-citation-actions">
            {indexed?.id && <SourceReader source={indexed} citation={source} load={loadPreview}>
              <Button type="button" variant="ghost" size="xs">Open document <ArrowRight aria-hidden="true" /></Button>
            </SourceReader>}
            {source.excerpt && <CopyText text={source.excerpt} label="Copy source excerpt" />}
          </div>
        </div>
      </details>
    </li>
  )
}

function ChatTurn({ question, answer, title, version, sources, loadPreview }) {
  const [copyState, setCopyState] = useState('idle')
  const hasSources = answer.citations.length > 0
  const status = answer.status === 'clarify' ? 'Clarification needed' :
    answer.status === 'refuse' ? 'Outside scope' : hasSources ? 'Source cited' : ''
  const copyLabel = hasSources ? 'Copy answer with sources' : 'Copy answer'

  async function copyAnswer() {
    setCopyState('copying')
    try {
      await navigator.clipboard.writeText(answerWithSources(answer))
      setCopyState('copied')
    } catch {
      setCopyState('manual')
    }
  }

  return (
    <article className="chat-turn">
      <p className="chat-question">{question}</p>
      <div className="chat-response">
        <div className="chat-response-label">
          <span className="chat-avatar"><Mark size={17} /></span>
          <p>{title} <span>· v{version}{status && ` · ${status}`}</span></p>
        </div>
        <div className="chat-response-body">
          <p className="chat-reply">{answer.text.split(/(\*\*[^*\n]+\*\*)/).map((part, index) =>
            index % 2 ? <strong key={index}>{part.slice(2, -2)}</strong> : part)}</p>
          {hasSources && (
            <ul className="chat-citations" aria-label="Sources">
              {answer.citations.map((source) => (
                <ChatCitation key={source.id} source={source} loadPreview={loadPreview}
                  indexed={sources.find(({ path }) => path === source.name)} />
              ))}
            </ul>
          )}
          <Button variant="ghost" size="icon-xs" className="chat-copy" type="button" onClick={copyAnswer}
            disabled={copyState === 'copying'} title={copyLabel} aria-label={copyLabel}>
            <Copy aria-hidden="true" />
          </Button>
          <span className="chat-copy-status" role="status">
            {copyState === 'copied' && (hasSources ? 'Copied answer and sources.' : 'Copied answer.')}
            {copyState === 'manual' && 'Clipboard access is unavailable. Select and copy the text below.'}
          </span>
          {copyState === 'manual' && (
            <textarea aria-label={hasSources ? 'Answer and sources to copy' : 'Answer to copy'}
              className="chat-copy-fallback" onFocus={(event) => event.currentTarget.select()} readOnly
              rows={4} value={answerWithSources(answer)} />
          )}
        </div>
      </div>
    </article>
  )
}

export function AgentChat({
  turns, job, expired, draft, onDraft, questionInput, onSubmit, onAsk, onStop, disabled, pendingText, refilling, failure, loadPreview,
  title, version, dark, sourceCount, onSources,
}) {
  const answering = Boolean(pendingText)
  const empty = !expired && !turns.length && !answering && !failure
  const lastAnswer = turns.at(-1)?.answer
  const selection = selectSuggestions(job?.suggested_questions || [], turns)
  const suggestions = lastAnswer?.status === 'clarify' ? [] : selection.visible
  const transcript = useRef(null)
  const form = useRef(null)
  const followLatest = useRef(true)
  const [away, setAway] = useState(false)

  useLayoutEffect(() => {
    const messages = transcript.current
    if (messages) {
      messages.scrollTop = messages.scrollHeight
      followLatest.current = true
    }
  }, [turns.length, answering, failure])

  useLayoutEffect(() => {
    const messages = transcript.current
    if (!messages) return
    const observer = new ResizeObserver(() => {
      if (followLatest.current) messages.scrollTop = messages.scrollHeight
    })
    observer.observe(messages)
    return () => observer.disconnect()
  }, [])

  function onScroll({ currentTarget: element }) {
    followLatest.current = element.scrollHeight - element.scrollTop - element.clientHeight < 20
    setAway(!followLatest.current)
    element.dataset.scrollAbove = element.scrollTop > 2
  }

  const suggestionsRow = suggestions.length > 0 && !answering && !failure && (
    <div className="chat-actions" aria-label="Suggested questions">
      {suggestions.map(({ question }) => (
        <Button type="button" size="xs" variant="outline" key={question} disabled={disabled}
          onClick={() => onAsk({ text: question, suggestion: question })}>{question}<ArrowRight aria-hidden="true" /></Button>
      ))}
    </div>
  )

  return (
    <section className="chat-column" data-empty={empty} aria-label="Chat with this agent">
      {empty && <GhostFibersBackdrop dark={dark} />}
      <div className="chat-flow" ref={transcript} role="log" aria-label="Conversation" onScroll={onScroll}>
        {turns.map(({ question, answer }, index) => <ChatTurn key={index} question={question} answer={answer} title={title} version={version}
          sources={job?.requirements?.sources ?? []} loadPreview={loadPreview} />)}
        {answering && (
          <article className="chat-turn pending-turn" aria-label="Question being answered">
            <p className="chat-question">{pendingText}</p>
            <div className="chat-pending" role="status"><Mark size={21} /><span className="chat-thinking-dot" /><span>Checking the sources…</span></div>
          </article>
        )}
        {failure && <article className="chat-turn">
          <p className="chat-question">{failure.input.text}</p>
          <div className="chat-failure" role="alert">
            <CircleAlert size={17} aria-hidden="true" />
            <div><strong>Couldn’t get a reply</strong><p>{failure.message}</p></div>
            <Button type="button" size="sm" variant="outline" disabled={disabled} onClick={() => onAsk(failure.input)}>
              <RotateCcw aria-hidden="true" />Retry
            </Button>
          </div>
        </article>}
        {empty && (
          <div className="chat-welcome">
            <div className="chat-welcome-art">
              <span className="ghost-fibers-emblem"><Mark size={64} /></span>
            </div>
            <h2>What would you like to test?</h2>
            <p>Ask a question about this agent’s source documents.</p>
            {suggestionsRow}
          </div>
        )}
      </div>
      {!expired && (
        <div className="chat-dock">
          {away ? <Button type="button" size="icon-sm" variant="outline" className="chat-jump" aria-label="Jump to latest message"
            onClick={() => transcript.current?.scrollTo({ top: transcript.current.scrollHeight })}><ArrowDown aria-hidden="true" /></Button>
            : !empty && suggestionsRow}
          {!answering && !failure && lastAnswer?.status === 'clarify' && lastAnswer.clarification_options?.length > 0 && (
            <div className="chat-actions" aria-label="Clarification options">
              {lastAnswer.clarification_options.map((option) => <Button key={option} type="button" size="xs" variant="outline"
                disabled={disabled} onClick={() => onAsk({ text: option, suggestion: null })}>{option}</Button>)}
            </div>
          )}
          {refilling && selection.unusedCount < SUGGESTION_SLOTS && <p className="chat-answering" role="status">Finding more questions from your files…</p>}
          <form ref={form} className="composer" onSubmit={onSubmit}>
            <InputGroup className="chat-composer">
              <InputGroupTextarea id="question" ref={questionInput} rows={1} value={draft.text} maxLength={2000}
                aria-label="Ask a question" aria-describedby="question-format" placeholder="Ask about your source documents…"
                onChange={(event) => onDraft({
                  text: event.target.value,
                  suggestion: event.target.value.trim() ? draft.suggestion : null,
                })}
                onKeyDown={(event) => {
                  if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
                  event.preventDefault()
                  if (!disabled && draft.text.trim()) form.current?.requestSubmit()
                }}
                disabled={answering} required
              />
              <InputGroupAddon align="block-end" className="chat-composer-actions">
                <Button type="button" variant="outline" size="sm" onClick={onSources}>
                  <Files aria-hidden="true" />{sourceCount} {sourceCount === 1 ? 'source' : 'sources'}
                </Button>
                <span className="chat-send-hint">{answering ? 'Reply in progress' : 'Enter to send'}</span>
                {answering
                  ? <Button type="button" size="icon-sm" className="chat-send" onClick={onStop} aria-label="Stop reply" title="Stop reply"><Square aria-hidden="true" /></Button>
                  : <Button type="submit" size="icon-sm" className="chat-send" disabled={disabled || !draft.text.trim()} aria-label="Send question" title="Send question"><ArrowUp aria-hidden="true" /></Button>}
              </InputGroupAddon>
            </InputGroup>
            <small id="question-format" className={lastAnswer?.clarification_id ? 'chat-answering' : 'sr-only'}>
              {lastAnswer?.clarification_id ? 'Reply with one of the items above to continue your request.'
                : 'For multiple questions, number each one on a separate line.'}
            </small>
          </form>
        </div>
      )}
    </section>
  )
}
