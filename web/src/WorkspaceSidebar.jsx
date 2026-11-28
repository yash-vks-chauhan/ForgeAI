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
  agents, active, historyLocked, canStartChat, sampleOpen, onSample, onBuild, onNewChat,
  onSelectAgent, onSelectChat,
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
          {agents.map((agent) => {
            const current = agent.versions.find((version) => version.id === agent.currentId)
            const status = agentStatus(current)
            return <li key={agent.id} className="history-agent">
              <div className="history-agent-heading">
                <h3>
                  <button type="button" className="chat-link agent-link" title={agent.title} onClick={() => onSelectAgent(agent.currentId)}>
                    {agent.title}
                  </button>
                </h3>
                {status && <small className="agent-status">{status}</small>}
              </div>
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
          })}
        </ul>
      )}
    </nav>
  )
}
