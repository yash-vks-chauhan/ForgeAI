import React from 'react'
import { chatTitle } from './workspace-session.js'

function agentStatus(agent) {
  if (agent.status === 'running') return 'Building'
  if (agent.status === 'expired') return 'Expired'
  if (agent.status === 'failed') return 'Build failed'
  if (agent.status === 'completed' && !agent.hasAgent) return 'No chat agent'
  return null
}

export function WorkspaceSidebar({
  agents, active, historyLocked, canStartChat, onBuild, onNewChat, onSelectChat,
}) {
  return (
    <nav className="workspace-nav" aria-label="Agent workspace">
      <div className="sidebar-actions">
        <button type="button" className="new-agent" onClick={onBuild} aria-current={active ? undefined : 'page'}>
          <span aria-hidden="true">+</span> New agent
        </button>
        <button type="button" className="new-chat" disabled={!canStartChat} onClick={onNewChat}>
          <span aria-hidden="true">+</span> New chat
        </button>
      </div>

      <h2 className="history-heading">Recent chats</h2>
      {historyLocked && <p className="history-empty">Enter the reviewer token to reopen your chats.</p>}
      {!historyLocked && !agents.length && <p className="history-empty">Your chats will appear here after you build an agent.</p>}
      {!historyLocked && agents.length > 0 && (
        <ul className="agent-history">
          {agents.map((agent) => (
            <li key={agent.id} className="history-agent">
              <div className="history-agent-heading">
                <h3 title={agent.title}>{agent.title}</h3>
                {agentStatus(agent) && <small className="agent-status">{agentStatus(agent)}</small>}
              </div>
              <ul>
                {agent.chats.map((chat) => (
                  <li key={chat.id}>
                    <button
                      type="button"
                      className="chat-link"
                      aria-current={active?.runId === agent.id && active.chatId === chat.id ? 'page' : undefined}
                      onClick={() => onSelectChat(agent.id, chat.id)}
                      title={chat.turns[0]?.question || 'New chat'}
                    >
                      {chatTitle(chat)}
                    </button>
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ul>
      )}
    </nav>
  )
}
