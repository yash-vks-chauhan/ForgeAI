import { useLayoutEffect, useRef, useState } from 'react'
import { ArrowDown, ArrowUp, CircleAlert, CircleCheck, Copy, Files, RotateCcw, Square } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { InputGroup, InputGroupAddon, InputGroupTextarea } from '@/components/ui/input-group'
import { Mark } from './Brand.jsx'
import { GhostFibersBackdrop } from './backdrops.jsx'
import { LoadingStatus, SkeletonBlock, SkeletonLines } from './LoadingSkeleton.jsx'
import { ChatCitations } from './ChatCitations.jsx'
import { ChatReply, ChatTopics } from './ChatTopics.jsx'
import { questionTopics } from './chat-topics.js'
import { answerWithSources, chatSources } from './chat-answer.js'
import { agentIdentity } from './agent-identity.js'
import { selectSuggestions, SUGGESTION_SLOTS } from './suggestion-selection.js'
import './agent-chat.css'

const motionReduced = () => matchMedia('(prefers-reduced-motion: reduce)').matches

function ChatTurn({ question, answer, title, sources, loadPreview, linkedTopics, children, failure, onAsk, disabled }) {
  const [copyState, setCopyState] = useState('idle')
  const { files, tools } = chatSources(answer?.citations ?? [], sources)
  const count = files.length + tools.length
  const hasSources = count > 0
  const status = !answer ? 'Checking sources' : answer.status === 'clarify' ? 'Clarification needed' :
    answer.status === 'refuse' ? 'Outside scope' : count > 1 ? 'Sources cited' : hasSources ? 'Source cited' : ''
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

  const copy = answer && <>
    <Button variant="ghost" size="icon-xs" className="chat-copy" type="button" onClick={copyAnswer}
      disabled={copyState === 'copying'} title={copyLabel} aria-label={copyLabel}>
      {copyState === 'copied' ? <CircleCheck aria-hidden="true" /> : <Copy aria-hidden="true" />}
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
  </>

  return (
    <article className="chat-turn" aria-label={answer || failure ? undefined : 'Question being answered'}>
      <p className="chat-question">{question}</p>
      {failure ? <div className="chat-failure motion-enter" role="alert">
        <CircleAlert size={17} aria-hidden="true" />
        <div><strong>Couldn’t get a reply</strong><p>{failure.message}</p></div>
        <Button type="button" size="sm" variant="outline" disabled={disabled} onClick={() => onAsk(failure.input)}>
          <RotateCcw aria-hidden="true" />Retry
        </Button>
      </div> : <div className={answer ? 'chat-response' : 'chat-response chat-pending'}>
        <span className="chat-avatar"><Mark size={20} /></span>
        <div className="chat-response-body">
          <div className="chat-response-label"><strong>{title}</strong>
            {status && <span key={status} role={answer ? undefined : 'status'}>
              {hasSources && <CircleCheck size={13} aria-hidden="true" />}{status}
            </span>}
          </div>
          {!answer ? <div className="chat-wait" aria-hidden="true"><i /><i /><i /></div> : (
            <div className="chat-arrived">
              <ChatReply text={answer.text} topics={linkedTopics} onAsk={onAsk} />
              {hasSources ? <ChatCitations files={files} tools={tools} question={question} answer={answer.text} loadPreview={loadPreview}>
                {copy}
              </ChatCitations> : copy}
              {children}
            </div>
          )}
        </div>
      </div>}
    </article>
  )
}

// Clear completed or cancelled entrances so a motion preference change
// cannot replay the conversation. The waiting dots run independently.
function animateTurn(turn, phase) {
  turn.dataset[phase] = ''
  const entrances = turn.getAnimations({ subtree: true })
    .filter(animation => animation.animationName?.startsWith('chat-') && animation.effect.getTiming().iterations === 1)
  Promise.allSettled(entrances.map(animation => animation.finished)).then(() => delete turn.dataset[phase])
}

function useChatFlow(count, pendingText, failure, loading, showTopics) {
  const transcript = useRef(null)
  const thread = useRef(null)
  const followLatest = useRef(true)
  const previous = useRef({ pendingText, failure, count })
  const shift = useRef(null)
  const [away, setAway] = useState(false)
  const hasTurns = count > 0

  useLayoutEffect(() => {
    const messages = transcript.current
    const list = thread.current
    const prior = previous.current
    const started = pendingText && pendingText !== prior.pendingText
    const received = prior.pendingText && !pendingText && count > prior.count
    previous.current = { pendingText, failure, count }
    if (started) followLatest.current = true
    if (!messages || !followLatest.current) return

    // Anchor immediately, then ease the visible distance. A quick reply can
    // interrupt the send animation, so measure its current position first.
    const moving = list && (started || received) && !motionReduced()
    const before = moving && list.getBoundingClientRect().top
    shift.current?.cancel()
    const latest = list?.lastElementChild
    // Keep the beginning of a long reply in view.
    const response = received && latest?.querySelector('.chat-response')
    messages.scrollTop = response
      ? messages.scrollTop + response.getBoundingClientRect().top - messages.getBoundingClientRect().top - 20
      : messages.scrollHeight
    if (!moving) return
    const distance = Math.min(before - list.getBoundingClientRect().top, messages.clientHeight / 2)
    if (distance > 1) {
      shift.current = list.animate([{ transform: `translateY(${distance}px)` }, { transform: 'none' }],
        { duration: 250, easing: 'cubic-bezier(.33,1,.67,1)' })
    }
    if (received) animateTurn(latest, 'received')
    else if (pendingText !== prior.failure?.input.text.trim()) animateTurn(latest, 'sent')
  }, [count, pendingText, failure, loading, showTopics])

  useLayoutEffect(() => {
    const messages = transcript.current
    if (!messages) return
    const observer = new ResizeObserver(() => {
      if (followLatest.current) messages.scrollTop = messages.scrollHeight
    })
    observer.observe(messages)
    return () => observer.disconnect()
  }, [])

  // A closing source drawer can shrink the thread without a scroll event.
  useLayoutEffect(() => {
    const messages = transcript.current
    if (!hasTurns || !messages || !thread.current) return
    const observer = new ResizeObserver(() => {
      if (messages.scrollHeight <= messages.clientHeight) {
        followLatest.current = true
        setAway(false)
      }
    })
    observer.observe(thread.current)
    return () => observer.disconnect()
  }, [hasTurns])

  function onScroll({ currentTarget: element }) {
    followLatest.current = element.scrollHeight - element.scrollTop - element.clientHeight < 20
    setAway(!followLatest.current)
    element.dataset.scrollAbove = element.scrollTop > 2
  }

  return { transcript, thread, away, onScroll }
}

export function AgentChat({
  turns, job, expired, draft, onDraft, questionInput, onSubmit, onAsk, onStop, disabled, pendingText, refilling, failure, loadPreview,
  title, dark, sourceCount, onSources, loading,
}) {
  const answering = Boolean(pendingText)
  const empty = !loading && !expired && !turns.length && !answering && !failure
  const lastAnswer = turns.at(-1)?.answer
  const displayTitle = agentIdentity(title).title
  const selection = selectSuggestions(job?.suggested_questions || [], turns)
  const selected = draft.text === draft.suggestion ? draft.suggestion : null
  const canSuggest = !disabled && !expired && !loading && !answering && !failure &&
    lastAnswer?.status !== 'clarify' && (!draft.text || selected)
  const topics = canSuggest ? questionTopics(selection.visible) : []
  const form = useRef(null)
  const { transcript, thread, away, onScroll } = useChatFlow(turns.length, pendingText, failure, loading, topics.length > 0)

  function selectTopic(question) {
    onDraft({ text: question ?? '', suggestion: question })
    if (matchMedia('(pointer: fine)').matches) questionInput.current?.focus({ preventScroll: true })
  }

  const topicRow = topics.length > 0 && (
    <ChatTopics topics={topics} selected={selected} onSelect={selectTopic} />
  )
  const clarificationChoices = !answering && !failure && lastAnswer?.status === 'clarify' &&
    lastAnswer.clarification_options?.length > 0 && (
      <div className="chat-actions chat-clarification" aria-label="Clarification options">
        {lastAnswer.clarification_options.map((option) => <Button key={option} type="button" size="xs" variant="outline"
          disabled={disabled} onClick={() => {
            onDraft({ text: option, suggestion: null })
            questionInput.current?.focus()
          }}>{option}</Button>)}
      </div>
    )

  const inFlight = answering || failure
  const displayedTurns = inFlight ? [...turns, { question: answering ? pendingText : failure.input.text.trim() }] : turns

  return <>
    {empty && <GhostFibersBackdrop dark={dark} />}
    <section className="chat-column" data-empty={empty} data-loading={loading ? 'chat' : undefined}
      aria-label="Chat with this agent" aria-busy={loading || undefined}>
      {loading && <LoadingStatus>Opening test chat…</LoadingStatus>}
      <div className="chat-flow" ref={transcript} role="log" aria-label="Conversation" onScroll={onScroll}>
        {displayedTurns.length > 0 && <div className="chat-thread-clip">
          <div className="chat-thread" ref={thread}>
            {displayedTurns.map(({ question, answer }, index) => <ChatTurn key={`${index}:${question}`} question={question} answer={answer} title={displayTitle}
              sources={job?.requirements?.sources ?? []} loadPreview={loadPreview}
              failure={!answer && !answering ? failure : null} onAsk={onAsk} disabled={disabled}
              linkedTopics={index === turns.length - 1 && answer?.status === 'answer' && !draft.text ? topics : null}>
              {index === turns.length - 1 && (clarificationChoices || topicRow)}
            </ChatTurn>)}
          </div>
        </div>}
        {loading && !turns.length && <div className="chat-pane-skeleton" aria-hidden="true">
          <SkeletonBlock className="chat-question" width="55%" height="38px" radius="16px" />
          <div className="chat-response">
            <span className="chat-avatar"><Mark size={17} /></span>
            <SkeletonLines className="chat-reply-skeleton" widths={[45, 89, 68]} />
          </div>
        </div>}
        {empty && (
          <div className="chat-welcome">
            <span className="ghost-fibers-emblem"><Mark size={64} /></span>
            <h2>What would you like to test?</h2>
            <p>Ask a question about this agent’s source documents.</p>
          </div>
        )}
      </div>
      {!expired && (
        <div className="chat-dock">
          {away && <Button type="button" size="icon-sm" variant="outline" className="chat-jump" aria-label="Jump to latest message"
            onClick={() => transcript.current?.scrollTo({ top: transcript.current.scrollHeight, behavior: motionReduced() ? 'instant' : 'smooth' })}>
            <ArrowDown aria-hidden="true" />
          </Button>}
          {empty && topicRow}
          {canSuggest && refilling && selection.unusedCount < SUGGESTION_SLOTS && <p className="chat-answering" role="status">Finding more questions from your files…</p>}
          <form ref={form} className="composer" onSubmit={onSubmit}>
            <InputGroup className="chat-composer">
              <InputGroupTextarea id="question" ref={questionInput} rows={1} value={answering ? '' : draft.text} maxLength={2000}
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
                readOnly={answering} required
              />
              <InputGroupAddon align="block-end" className="chat-composer-actions">
                <Button type="button" variant="outline" size="sm" onClick={onSources} disabled={loading}>
                  <Files aria-hidden="true" />{loading ? 'Sources' : `${sourceCount} ${sourceCount === 1 ? 'source' : 'sources'}`}
                </Button>
                {selected && !answering && <Button type="button" variant="ghost" size="sm" className="chat-topic-clear"
                  aria-label="Clear suggested draft" onClick={() => selectTopic(null)}>Clear</Button>}
                <span className="chat-send-hint">{answering ? 'Reply in progress' : 'Enter to send'}</span>
                {answering
                  ? <Button type="button" size="icon-sm" className="chat-send" onClick={(event) => {
                    event.preventDefault()
                    onStop()
                  }} aria-label="Stop reply" title="Stop reply"><Square aria-hidden="true" /></Button>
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
  </>
}
