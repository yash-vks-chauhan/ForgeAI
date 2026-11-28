import React, { useEffect, useId, useRef, useState } from 'react'
import { canDeleteAgent, chatTitle, maxAgentTitleLength, normalizeAgentTitle } from './workspace-session.js'

function agentStatus(version) {
  if (version?.status === 'running') return 'Building'
  if (version?.status === 'expired') return 'Expired'
  if (version?.status === 'failed') return 'Build failed'
  if (version?.status === 'completed' && !version.hasAgent) return 'No chat agent'
  return null
}

function HistoryItem({ kind, title, label, disclosure, status, onRename, onDelete, onNewChat, onBuildResults, onDeleted, children }) {
  const [panel, setPanel] = useState(null)
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const optionsButton = useRef(null)
  const input = useRef(null)
  const cancelDelete = useRef(null)
  const panelId = useId()
  const inputId = useId()
  const messageId = useId()
  const errorId = useId()
  const kindName = kind === 'agent' ? 'Agent' : 'Chat'

  useEffect(() => {
    if (panel === 'rename') {
      input.current?.focus()
      input.current?.select()
    } else if (panel === 'delete') {
      cancelDelete.current?.focus()
    }
  }, [panel])

  function closePanel() {
    setPanel(null)
    setError('')
    optionsButton.current?.focus()
  }

  function renamePanel() {
    setDraft(title)
    setError('')
    setPanel('rename')
  }

  async function submitRename(event) {
    event.preventDefault()
    if (pending) return
    const name = normalizeAgentTitle(draft)
    if (!name) {
      setError(`Enter a name between 1 and ${maxAgentTitleLength} characters.`)
      input.current?.focus()
      return
    }
    setPending(true)
    setError('')
    try {
      if (await onRename(name)) closePanel()
      else setError('Could not save the name in this browser. Try again.')
    } catch {
      setError('Could not save the name in this browser. Try again.')
    } finally {
      setPending(false)
    }
  }

  async function confirmDelete() {
    if (pending || !onDelete) return
    setPending(true)
    setError('')
    try {
      if (await onDelete()) onDeleted()
      else setError(`Could not delete this ${kind} from this browser. Try again.`)
    } catch {
      setError(`Could not delete this ${kind} from this browser. Try again.`)
    } finally {
      setPending(false)
    }
  }

  return (
    <li className={kind === 'agent' ? 'history-agent' : 'history-chat'}>
      <div className="history-item-controls" onKeyDown={(event) => {
        if (event.key === 'Escape' && panel && !pending) {
          event.preventDefault()
          event.stopPropagation()
          closePanel()
        }
      }}>
        <div className="history-item-heading">
          {disclosure}
          {label}
          {status && <small className="agent-status">{status}</small>}
          <button
            type="button"
            className="history-options-toggle"
            ref={optionsButton}
            aria-label={`${kindName} options for ${title}`}
            aria-expanded={Boolean(panel)}
            aria-controls={panel ? panelId : undefined}
            aria-disabled={pending}
            onClick={() => {
              if (pending) return
              if (panel) closePanel()
              else setPanel('options')
            }}
          >
            <span aria-hidden="true">•••</span>
          </button>
        </div>
        {panel === 'options' && (
          <div id={panelId} className="history-item-panel history-action-buttons" role="group" aria-label={`${kindName} actions`}>
            {kind === 'agent' && (
              <>
                <button type="button" disabled={!onNewChat} onClick={() => { closePanel(); onNewChat() }}>
                  New chat
                </button>
                <button type="button" onClick={() => { closePanel(); onBuildResults() }}>
                  Build results
                </button>
              </>
            )}
            <button type="button" aria-label={`Rename ${kind}`} disabled={!onRename} onClick={renamePanel}>Rename</button>
            <button
              type="button"
              className="history-danger"
              aria-label={`Delete ${kind}`}
              disabled={!onDelete}
              onClick={() => setPanel('delete')}
            >
              Delete
            </button>
          </div>
        )}
        {panel === 'rename' && (
          <form id={panelId} className="history-item-panel history-rename-form" onSubmit={submitRename}>
            <label htmlFor={inputId}>{kindName} name</label>
            <input
              ref={input}
              id={inputId}
              value={draft}
              maxLength={maxAgentTitleLength}
              readOnly={pending}
              required
              aria-invalid={Boolean(error && !normalizeAgentTitle(draft))}
              aria-describedby={error ? errorId : undefined}
              onChange={(event) => { setDraft(event.target.value); setError('') }}
            />
            <div className="history-action-buttons">
              <button type="submit" disabled={pending}>{pending ? 'Saving…' : 'Save name'}</button>
              <button type="button" disabled={pending} onClick={closePanel}>Cancel</button>
            </div>
            {error && <p id={errorId} role="alert" className="history-action-error">{error}</p>}
          </form>
        )}
        {panel === 'delete' && (
          <div id={panelId} className="history-item-panel" role="group" aria-label={`Confirm ${kind} deletion`}>
            <p id={messageId}>
              Delete this {kind} from this browser?{kind === 'agent' && ' Its versions and chats will also be removed.'}
            </p>
            <div className="history-action-buttons">
              <button
                type="button"
                className="history-danger"
                aria-describedby={messageId}
                disabled={pending || !onDelete}
                onClick={confirmDelete}
              >
                {pending ? 'Deleting…' : `Delete ${kind}`}
              </button>
              <button type="button" ref={cancelDelete} disabled={pending} onClick={closePanel}>Cancel</button>
            </div>
            {error && <p role="alert" className="history-action-error">{error}</p>}
          </div>
        )}
      </div>
      {children}
    </li>
  )
}

function AgentHistoryItem({ agent, active, deletionDisabled, onSelectAgent, onSelectChat, onRename,
  onRenameChat, onDeleteAgent, onDeleteChat, onAgentNewChat, onDeleted }) {
  const [expanded, setExpanded] = useState(true)
  const chatsId = useId()
  const current = agent.versions.find((version) => version.id === agent.currentId)
  const chats = agent.chats.filter((chat) => chat.turns.length > 0)
  const canDelete = !deletionDisabled && canDeleteAgent(agent)
  const canStartChat = current?.status === 'completed' && current.hasAgent
  const isActive = active?.runId === agent.currentId && active.view === 'overview'
  const activeChatId = active?.view === 'chat' && agent.chats.some((chat) =>
    chat.id === active.chatId && chat.runId === active.runId) ? active.chatId : null

  useEffect(() => {
    if (activeChatId) setExpanded(true)
  }, [activeChatId])

  function openBuildResults() {
    onSelectAgent(agent.currentId)
  }

  function openNewChat() {
    setExpanded(true)
    onAgentNewChat(agent.id)
  }

  async function renameAgent(title) {
    const saved = await onRename(agent.id, title)
    return saved === true || saved?.agents.some((item) => item.id === agent.id && item.title === title)
  }

  async function deleteAgent() {
    const saved = await onDeleteAgent(agent.id)
    return saved === true || (Array.isArray(saved?.agents) && !saved.agents.some((item) => item.id === agent.id))
  }

  return (
    <HistoryItem
      kind="agent"
      title={agent.title}
      disclosure={chats.length > 0 && (
        <button
          type="button"
          className="history-group-toggle"
          aria-label={`${expanded ? 'Collapse' : 'Expand'} chats for ${agent.title}`}
          aria-expanded={expanded}
          aria-controls={chatsId}
          onClick={() => setExpanded((open) => !open)}
        >
          <span aria-hidden="true" />
        </button>
      )}
      label={(
        <h3>
          <button
            type="button"
            className="chat-link agent-link"
            title={agent.title}
            aria-current={isActive ? 'page' : undefined}
            onClick={openBuildResults}
          >
            {agent.title}
          </button>
        </h3>
      )}
      status={agentStatus(current)}
      onRename={onRename && renameAgent}
      onDelete={canDelete && onDeleteAgent ? deleteAgent : undefined}
      onNewChat={canStartChat && onAgentNewChat ? openNewChat : undefined}
      onBuildResults={openBuildResults}
      onDeleted={onDeleted}
    >
      {chats.length > 0 && (
        <ul id={chatsId} hidden={!expanded} aria-label={`Chats for ${agent.title}`}>
          {chats.map((chat) => (
            <ChatHistoryItem
              key={chat.id}
              chat={chat}
              active={active}
              onSelectChat={onSelectChat}
              onRenameChat={onRenameChat}
              onDeleteChat={deletionDisabled ? undefined : onDeleteChat}
              onDeleted={onDeleted}
            />
          ))}
        </ul>
      )}
    </HistoryItem>
  )
}

function ChatHistoryItem({ chat, active, onSelectChat, onRenameChat, onDeleteChat, onDeleted }) {
  const label = chatTitle(chat)
  const title = chat.title || label
  const isActive = active?.runId === chat.runId && active.chatId === chat.id && active.view === 'chat'

  async function renameChat(name) {
    const saved = await onRenameChat(chat.runId, chat.id, name)
    return saved === true || saved?.agents.some((item) => item.chats.some((candidate) =>
      candidate.runId === chat.runId && candidate.id === chat.id && candidate.title === name))
  }

  async function deleteChat() {
    const saved = await onDeleteChat(chat.runId, chat.id)
    return saved === true || (Array.isArray(saved?.agents) && !saved.agents.some((item) => item.chats.some((candidate) =>
      candidate.runId === chat.runId && candidate.id === chat.id)))
  }

  return (
    <HistoryItem
      kind="chat"
      title={title}
      label={(
        <button
          type="button"
          className="chat-link"
          aria-current={isActive ? 'page' : undefined}
          onClick={() => onSelectChat(chat.runId, chat.id)}
          title={chat.title || chat.turns[0]?.question || label}
        >
          {label}
        </button>
      )}
      onRename={onRenameChat && renameChat}
      onDelete={onDeleteChat && deleteChat}
      onDeleted={onDeleted}
    />
  )
}

export function WorkspaceSidebar({
  agents, active, historyLocked, canStartChat, sampleOpen, deletionDisabled, onSample, onBuild, onNewChat,
  onSelectAgent, onSelectChat, onRename, onRenameChat, onDeleteAgent, onDeleteChat, onAgentNewChat,
}) {
  const historyHeading = useRef(null)

  return (
    <nav className="workspace-nav" aria-label="Agent workspace">
      <div className="sidebar-actions">
        <button type="button" className="new-agent" onClick={onBuild} aria-current={active || sampleOpen ? undefined : 'page'}>
          <span aria-hidden="true">+</span> New agent
        </button>
        <button type="button" className="new-chat" disabled={!canStartChat} onClick={onNewChat}>
          <span aria-hidden="true">+</span> New chat
        </button>
      </div>
      <button className="chat-link sample-link" type="button" onClick={onSample} aria-current={sampleOpen ? 'page' : undefined}>
        Try a sample
      </button>

      <h2 className="history-heading" ref={historyHeading} tabIndex={-1}>Recent chats</h2>
      {historyLocked && <p className="history-empty">Enter the reviewer token to open saved agents and chats.</p>}
      {!historyLocked && !agents.length && <p className="history-empty">Your agents and chats will appear here after you build an agent.</p>}
      {!historyLocked && agents.length > 0 && (
        <ul className="agent-history">
          {agents.map((agent) => (
            <AgentHistoryItem
              key={agent.id}
              agent={agent}
              active={active}
              deletionDisabled={deletionDisabled}
              onSelectAgent={onSelectAgent}
              onSelectChat={onSelectChat}
              onRename={onRename}
              onRenameChat={onRenameChat}
              onDeleteAgent={onDeleteAgent}
              onDeleteChat={onDeleteChat}
              onAgentNewChat={onAgentNewChat}
              onDeleted={() => historyHeading.current?.focus()}
            />
          ))}
        </ul>
      )}
    </nav>
  )
}
