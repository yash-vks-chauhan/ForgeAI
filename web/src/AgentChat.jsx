import React from 'react'
import { selectSuggestions, SUGGESTION_SLOTS } from './suggestion-selection.js'

export function AgentChat({
  turns, job, expired, draft, onDraft, questionInput, onSubmit, disabled, answering, refilling,
}) {
  const lastAnswer = turns.at(-1)?.answer
  const selection = selectSuggestions(job?.suggested_questions || [], turns)
  const suggestions = lastAnswer?.status === 'clarify' ? [] : selection.visible

  return (
    <section className="agent-chat" aria-labelledby="chat-heading">
      <h2 id="chat-heading">Chat with this agent</h2>
      {expired && <p className="expired-notice" role="status">This run has expired. Your conversation is still available in this tab. Build an agent to ask new questions.</p>}
      {turns.map(({ question, answer }, index) => (
        <article key={index}>
          <h3>{question}</h3>
          <p>{answer.text}</p>
          {answer.citations.length > 0 && (
            <ul aria-label="Sources">
              {answer.citations.map((source) => <li key={source.id}>{source.name}, {source.locator}</li>)}
            </ul>
          )}
        </article>
      ))}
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
