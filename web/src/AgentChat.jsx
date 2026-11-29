import { useLayoutEffect, useRef, useState } from 'react'
import { Copy, FileText } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { InputGroup, InputGroupAddon, InputGroupTextarea } from '@/components/ui/input-group'
import { Mark } from './Brand.jsx'
import { DocumentBackdrop } from './backdrops.jsx'
import { answerWithSources, sourceLabel } from './chat-answer.js'
import { selectSuggestions, SUGGESTION_SLOTS } from './suggestion-selection.js'

function ChatTurn({ question, answer, title, version }) {
  const [copyState, setCopyState] = useState('idle')
  const hasSources = answer.citations.length > 0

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
      <div className="chat-response-label"><Mark size={21} /><p>{title} <span>· v{version}</span></p></div>
      <p className="chat-reply">{answer.text}</p>
      {hasSources && (
        <ul className="chat-citations" aria-label="Sources">
          {answer.citations.map((source) => (
            <li className="chat-source" key={source.id}>
              {source.excerpt ? (
                <details className="chat-source-details">
                  <summary className="citation-trigger"><FileText size={13} aria-hidden="true" />{sourceLabel(source)}</summary>
                  <blockquote className="chat-source-excerpt">{source.excerpt}</blockquote>
                  {source.excerpt_truncated && <small>The source continues beyond this preview.</small>}
                </details>
              ) : sourceLabel(source)}
            </li>
          ))}
        </ul>
      )}
      <Button variant="ghost" size="icon-xs" className="chat-copy" type="button" onClick={copyAnswer} disabled={copyState === 'copying'}
        title={hasSources ? 'Copy answer with sources' : 'Copy answer'} aria-label={hasSources ? 'Copy answer with sources' : 'Copy answer'}>
        <Copy aria-hidden="true" />
      </Button>
      <span className="chat-copy-status" role="status">
        {copyState === 'copied' && (hasSources ? 'Copied answer and sources.' : 'Copied answer.')}
        {copyState === 'manual' && 'Clipboard access is unavailable. Select and copy the text below.'}
      </span>
      {copyState === 'manual' && (
        <textarea
          aria-label={hasSources ? 'Answer and sources to copy' : 'Answer to copy'}
          className="chat-copy-fallback"
          onFocus={(event) => event.currentTarget.select()}
          readOnly
          rows={4}
          value={answerWithSources(answer)}
        />
      )}
      </div>
    </article>
  )
}

export function AgentChat({
  turns, job, expired, draft, onDraft, questionInput, onSubmit, disabled, pendingText, refilling,
  title, version, dark, sourceCount, onSources,
}) {
  const answering = Boolean(pendingText)
  const lastAnswer = turns.at(-1)?.answer
  const selection = selectSuggestions(job?.suggested_questions || [], turns)
  const suggestions = lastAnswer?.status === 'clarify' ? [] : selection.visible
  const transcript = useRef(null)
  const form = useRef(null)
  const followLatest = useRef(true)

  useLayoutEffect(() => {
    const messages = transcript.current
    if (messages) {
      messages.scrollTop = messages.scrollHeight
      followLatest.current = true
    }
  }, [turns.length, answering])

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
    element.dataset.scrollAbove = element.scrollTop > 2
  }

  return (
    <section className="chat-column" aria-label="Chat with this agent">
      <div className="chat-flow" ref={transcript} role="log" aria-label="Conversation" onScroll={onScroll}>
        {turns.map(({ question, answer }, index) => <ChatTurn key={index} question={question} answer={answer} title={title} version={version} />)}
        {answering && (
          <article className="chat-turn pending-turn" aria-label="Question being answered">
            <p className="chat-question">{pendingText}</p>
            <div className="chat-pending" role="status"><Mark size={21} /><span>Checking the sources…</span></div>
          </article>
        )}
        {!expired && !turns.length && !answering && (
          <div className="chat-welcome">
            <DocumentBackdrop dark={dark} />
            <span className="chat-welcome-mark"><Mark size={29} /></span>
            <h2>Test your agent</h2>
            <p>Ask a question or try one of the suggestions.</p>
          </div>
        )}
      </div>
      {!expired && (
        <div className="chat-dock">
          {suggestions.length > 0 && (
            <div className="chat-actions" aria-label="Suggested questions">
              {suggestions.map(({ question }) => (
                <Button type="button" size="xs" variant="outline" key={question} disabled={answering} onClick={() => {
                  onDraft({ text: question, suggestion: question })
                  questionInput.current?.focus()
                }}>{question}</Button>
              ))}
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
                <Button type="button" variant="secondary" size="sm" onClick={onSources}>
                  <FileText aria-hidden="true" />{sourceCount} {sourceCount === 1 ? 'source' : 'sources'}
                </Button>
                <Button type="submit" size="sm" disabled={disabled || !draft.text.trim()}>{answering ? 'Answering…' : 'Send'}</Button>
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
