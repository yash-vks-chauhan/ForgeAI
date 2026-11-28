import React, { useState } from 'react'
import { answerWithSources, sourceLabel } from './chat-answer.js'
import { selectSuggestions, SUGGESTION_SLOTS } from './suggestion-selection.js'

function ChatTurn({ question, answer }) {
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
    <article>
      <h3>{question}</h3>
      <p>{answer.text}</p>
      {hasSources && (
        <ul aria-label="Sources">
          {answer.citations.map((source) => (
            <li key={source.id}>
              {source.excerpt ? (
                <details className="chat-source-details">
                  <summary>{sourceLabel(source)}</summary>
                  <blockquote className="chat-source-excerpt">{source.excerpt}</blockquote>
                  {source.excerpt_truncated && <small>The source continues beyond this preview.</small>}
                </details>
              ) : sourceLabel(source)}
            </li>
          ))}
        </ul>
      )}
      <button className="chat-copy" type="button" onClick={copyAnswer} disabled={copyState === 'copying'}>
        {hasSources ? 'Copy answer with sources' : 'Copy answer'}
      </button>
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
    </article>
  )
}

export function AgentChat({
  turns, job, expired, draft, onDraft, questionInput, onSubmit, disabled, answering, refilling,
}) {
  const lastAnswer = turns.at(-1)?.answer
  const selection = selectSuggestions(job?.suggested_questions || [], turns)
  const suggestions = lastAnswer?.status === 'clarify' ? [] : selection.visible

  return (
    <section className="agent-chat" aria-labelledby="chat-heading">
      <h2 id="chat-heading">Chat with this agent</h2>
      {expired && <p className="expired-notice" role="status">This run has expired. You can still read its saved chats. Build an agent to ask new questions.</p>}
      {!expired && !turns.length && <p className="chat-empty">Ask a question about the sources for this version.</p>}
      <div role="log" aria-label="Conversation">
        {turns.map(({ question, answer }, index) => (
          <ChatTurn key={index} question={question} answer={answer} />
        ))}
      </div>
      {!expired && (
        <>
          {suggestions.length > 0 && (
            <div className="suggested-questions" aria-labelledby="suggested-questions-heading">
              <h3 id="suggested-questions-heading">Suggested questions</h3>
              <ul>
                {suggestions.map(({ question }) => (
                  <li key={question}>
                    <button
                      type="button"
                      disabled={answering}
                      onClick={() => {
                        onDraft({ text: question, suggestion: question })
                        questionInput.current?.focus()
                      }}
                    >
                      {question}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {refilling && selection.unusedCount < SUGGESTION_SLOTS && (
            <p role="status"><small>Finding more questions from your files…</small></p>
          )}
          <form onSubmit={onSubmit}>
            <label htmlFor="question">Question</label>
            <textarea
              id="question"
              ref={questionInput}
              rows={2}
              value={draft.text}
              onChange={(event) => onDraft({
                text: event.target.value,
                suggestion: event.target.value.trim() ? draft.suggestion : null,
              })}
              disabled={answering}
              maxLength={2000}
              aria-describedby="question-format"
              required
            />
            <small id="question-format">
              {lastAnswer?.clarification_id
                ? 'Reply with one of the items above to continue your request.'
                : 'For multiple questions, number each one on a separate line.'}
            </small>
            <button disabled={disabled || !draft.text.trim()}>{answering ? 'Answering…' : 'Ask'}</button>
          </form>
        </>
      )}
    </section>
  )
}
