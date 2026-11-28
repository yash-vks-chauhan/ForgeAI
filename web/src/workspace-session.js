const workspaceKey = 'forgeai.workspace.v1'
const previousRunKey = 'forgeai.activeRun'
const statuses = new Set(['saved', 'running', 'completed', 'failed', 'expired'])
const validId = (value) => typeof value === 'string' && /^[A-Za-z0-9_-]{1,100}$/.test(value)

function emptyWorkspace() {
  return { agents: [], active: null }
}

function cleanChat(chat) {
  if (!chat || !validId(chat.id) || !Array.isArray(chat.turns)) return null
  const turns = chat.turns.flatMap((turn) => {
    if (typeof turn?.question !== 'string' || typeof turn.answer?.text !== 'string') return []
    const { answer } = turn
    return [{
      question: turn.question,
      suggestedQuestion: typeof turn.suggestedQuestion === 'string' ? turn.suggestedQuestion : null,
      answer: {
        text: answer.text,
        status: ['answer', 'clarify', 'refuse'].includes(answer.status) ? answer.status : 'answer',
        citations: (Array.isArray(answer.citations) ? answer.citations : []).flatMap((citation) =>
          typeof citation?.id === 'string' && typeof citation.name === 'string' && typeof citation.locator === 'string'
            ? [{ id: citation.id, name: citation.name, locator: citation.locator }]
            : []),
        ...(validId(answer.clarification_id) ? { clarification_id: answer.clarification_id } : {}),
      },
    }]
  })
  return { id: chat.id, turns }
}

export function readWorkspace(storage) {
  try {
    const raw = storage.getItem(workspaceKey)
    if (raw) {
      const data = JSON.parse(raw)
      const agents = (Array.isArray(data?.agents) ? data.agents : []).flatMap((agent) => {
        if (!validId(agent?.id) || !Array.isArray(agent.chats)) return []
        const chats = agent.chats.map(cleanChat).filter(Boolean)
        if (!chats.length) return []
        return [{
          id: agent.id,
          title: typeof agent.title === 'string' && agent.title.trim() ? agent.title : 'Saved agent',
          status: statuses.has(agent.status) ? agent.status : 'saved',
          hasAgent: agent.hasAgent === true,
          chats,
        }]
      })
      const active = agents.find((agent) => agent.id === data?.active?.runId)
        ?.chats.some((chat) => chat.id === data.active.chatId) ? data.active : null
      return {
        agents,
        active: active && {
          runId: active.runId,
          chatId: active.chatId,
          view: active.view === 'chat' ? 'chat' : 'overview',
        },
      }
    }
    const previous = storage.getItem(previousRunKey)
    if (validId(previous)) {
      return addAgent(emptyWorkspace(), { id: previous, title: 'Previous agent', status: 'saved', chatId: previous })
    }
  } catch {
    // A damaged or unavailable browser session leaves the builder usable.
  }
  return emptyWorkspace()
}

export function writeWorkspace(storage, workspace) {
  try {
    storage.setItem(workspaceKey, JSON.stringify(workspace))
    storage.removeItem(previousRunKey)
    return true
  } catch {
    return false
  }
}

export function agentTitle(brief) {
  const title = brief.trim().split(/[.!?\n]/, 1)[0]
    .replace(/^(?:please\s+)?(?:build|create|make|design)\s+(?:an?\s+)?/i, '')
    .trim()
  return shortTitle(title || 'New agent', 70)
}

function shortTitle(text, maxLength) {
  const normalized = text.trim().replace(/\s+/g, ' ')
  return normalized.length > maxLength ? `${normalized.slice(0, maxLength - 1).trimEnd()}…` : normalized
}

export function chatTitle(chat) {
  return chat.turns.length ? shortTitle(chat.turns[0].question, 55) : 'New chat'
}

function addAgent(workspace, { id, title, status, chatId }) {
  const agent = { id, title, status, hasAgent: false, chats: [{ id: chatId, turns: [] }] }
  return { agents: [agent, ...workspace.agents], active: { runId: id, chatId, view: 'overview' } }
}

function updateAgent(workspace, runId, update) {
  const agent = workspace.agents.find((item) => item.id === runId)
  if (!agent) return workspace
  const updated = update(agent)
  return updated === agent ? workspace : {
    ...workspace,
    agents: workspace.agents.map((item) => item.id === runId ? updated : item),
  }
}

export function workspaceReducer(workspace, action) {
  switch (action.type) {
    case 'build':
      return workspace.active ? { ...workspace, active: null } : workspace
    case 'add-agent':
      return addAgent(workspace, action)
    case 'select-chat':
      return {
        ...workspace,
        active: { runId: action.runId, chatId: action.chatId, view: action.view || 'chat' },
      }
    case 'show':
      return workspace.active
        ? { ...workspace, active: { ...workspace.active, view: action.view } } : workspace
    case 'new-chat': {
      const agent = workspace.agents.find((item) => item.id === action.runId)
      if (!agent || !agent.hasAgent || agent.status !== 'completed') return workspace
      const empty = agent.chats.find((chat) => !chat.turns.length)
      const chatId = empty?.id || action.chatId
      const next = empty ? workspace : updateAgent(workspace, agent.id, (item) => ({
        ...item,
        chats: [{ id: chatId, turns: [] }, ...item.chats],
      }))
      return { ...next, active: { runId: agent.id, chatId, view: 'chat' } }
    }
    case 'status':
      return updateAgent(workspace, action.runId, (agent) => {
        const hasAgent = action.hasAgent ?? agent.hasAgent
        return agent.status === action.status && agent.hasAgent === hasAgent
          ? agent : { ...agent, status: action.status, hasAgent }
      })
    case 'add-turn':
      return updateAgent(workspace, action.runId, (agent) => ({
        ...agent,
        chats: agent.chats.map((chat) => chat.id === action.chatId
          ? { ...chat, turns: [...chat.turns, action.turn] } : chat),
      }))
    default:
      return workspace
  }
}
