import React, { useEffect, useId, useRef, useState } from 'react'
import { chatTitle, maxAgentTitleLength, normalizeAgentTitle } from './workspace-session.js'

function agentStatus(agent) {
  if (agent.status === 'running') return 'Building'
  if (agent.status === 'expired') return 'Expired'
  if (agent.status === 'failed') return 'Build failed'
  if (agent.status === 'completed' && !agent.hasAgent) return 'No chat agent'
  return null
}

function AgentHistoryItem({ agent, active, onSelectAgent, onSelectChat, onRename }) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const input = useRef(null)
  const renameButton = useRef(null)
  const inputId = useId()
  const formId = useId()
  const errorId = useId()
  const current = agent.versions.find((version) => version.id === agent.currentId)
  const status = agentStatus(current)

  useEffect(() => {
    if (editing) {
      input.current?.focus()
      input.current?.select()
    }
  }, [editing])

  function closeEditor() {
    setEditing(false)
    renameButton.current?.focus()
  }

  function startEditing() {
    if (editing) {
      closeEditor()
      return
    }
    setDraft(agent.title)
    setError('')
    setEditing(true)
  }

  async function rename(event) {
    event.preventDefault()
    if (saving) return
    const name = normalizeAgentTitle(draft)
    if (!name) {
      setError(`Enter an agent name between 1 and ${maxAgentTitleLength} characters.`)
      input.current?.focus()
      return
    }
    setSaving(true)
    setError('')
    try {
      const workspace = await onRename(agent.id, name)
      if (workspace?.agents.find((item) => item.id === agent.id)?.title !== name) {
        setError('Could not save the name in this browser. Try again.')
        return
      }
      closeEditor()
    } catch {
      setError('Could not save the name in this browser. Try again.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <li className="history-agent">
      <div className="history-agent-heading">
        <h3>
          <button type="button" className="chat-link agent-link" title={agent.title} onClick={() => onSelectAgent(agent.currentId)}>
            {agent.title}
          </button>
        </h3>
        {status && <small className="agent-status">{status}</small>}
        <button
          type="button"
          className="agent-rename-button"
          ref={renameButton}
          aria-label={`Rename ${agent.title}`}
          aria-expanded={editing}
          aria-controls={editing ? formId : undefined}
          aria-disabled={saving}
          onClick={() => { if (!saving) startEditing() }}
        >
          Rename
        </button>
      </div>
      {editing && (
        <form
          id={formId}
          className="agent-rename-form"
          onSubmit={rename}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && !saving) {
              event.preventDefault()
              event.stopPropagation()
              closeEditor()
            }
          }}
        >
          <label htmlFor={inputId}>Agent name</label>
          <input
            ref={input}
            id={inputId}
            value={draft}
            maxLength={maxAgentTitleLength}
            readOnly={saving}
            required
            aria-invalid={Boolean(error && !normalizeAgentTitle(draft))}
            aria-describedby={error ? errorId : undefined}
            onChange={(event) => {
              setDraft(event.target.value)
              setError('')
            }}
          />
          <div className="agent-rename-actions">
            <button type="submit" disabled={saving}>{saving ? 'Saving…' : 'Save name'}</button>
            <button type="button" disabled={saving} onClick={closeEditor}>Cancel</button>
          </div>
          {error && <p id={errorId} role="alert" className="agent-rename-error">{error}</p>}
        </form>
      )}
      <ul>
        {agent.chats.filter((chat) => chat.turns.length > 0).map((chat) => (
          <li key={chat.id}>
            <button
              type="button"
              className="chat-link"
              aria-current={active?.runId === chat.runId && active.chatId === chat.id && active.view === 'chat' ? 'page' : undefined}
              onClick={() => onSelectChat(chat.runId, chat.id)}
              title={chat.turns[0]?.question || 'New chat'}
            >
              {chatTitle(chat)}
            </button>
          </li>
        ))}
      </ul>
    </li>
  )
}

export function WorkspaceSidebar({
  agents, active, historyLocked, canStartChat, sampleOpen, onSample, onBuild, onNewChat,
  onSelectAgent, onSelectChat, onRename,
}) {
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

      <h2 className="history-heading">Recent chats</h2>
      {historyLocked && <p className="history-empty">Enter the reviewer token to open saved agents and chats.</p>}
      {!historyLocked && !agents.length && <p className="history-empty">Your agents and chats will appear here after you build an agent.</p>}
      {!historyLocked && agents.length > 0 && (
        <ul className="agent-history">
          {agents.map((agent) => (
            <AgentHistoryItem
              key={agent.id}
              agent={agent}
              active={active}
              onSelectAgent={onSelectAgent}
              onSelectChat={onSelectChat}
              onRename={onRename}
            />
          ))}
        </ul>
      )}
    </nav>
  )
}
