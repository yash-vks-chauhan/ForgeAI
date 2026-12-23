const statuses = new Set(['saved', 'running', 'completed', 'failed', 'expired'])
const agentViews = new Set(['overview', 'sources', 'chat'])
const validId = (value) => typeof value === 'string' && /^[A-Za-z0-9_-]{1,100}$/.test(value)
const validView = (value, fallback = 'overview') => agentViews.has(value) ? value : fallback

export const emptyWorkspace = { agents: [], active: null }
export const maxAgentTitleLength = 70

export function isGoogleWorkspaceId(value) {
  return typeof value === 'string' && /^google-[0-9a-f]{64}$/.test(value)
}

export function workspaceStorageKeys(scope = 'legacy') {
  if (scope === null) return null
  if (scope !== 'legacy' && !isGoogleWorkspaceId(scope)) throw new TypeError('Invalid workspace scope.')
  const suffix = scope === 'legacy' ? '' : `.${scope}`
  return {
    database: `forgeai-workspace${suffix}`,
    session: `forgeai.workspace.v1${suffix}`,
    previousRun: scope === 'legacy' ? 'forgeai.activeRun' : null,
  }
}

export function findAgent(workspace, runId) {
  return workspace.agents.find((agent) => agent.versions.some((version) => version.id === runId))
}

export function canDeleteAgent(agent) {
  return Boolean(agent && !agent.versions.some((version) => version.status === 'running'))
}

function cleanCitation(citation) {
  if (typeof citation?.id !== 'string' || typeof citation.name !== 'string' ||
      typeof citation.locator !== 'string') return []
  const { id, name, locator, excerpt, excerpt_truncated: truncated } = citation
  return [{
    id, name, locator,
    ...(typeof excerpt === 'string' && excerpt.trim()
      ? { excerpt, ...(truncated === true ? { excerpt_truncated: true } : {}) }
      : {}),
  }]
}

function cleanChat(chat, runId) {
  if (!validId(chat?.id) || !Array.isArray(chat.turns)) return null
  const turns = chat.turns.flatMap((turn) => {
    if (typeof turn?.question !== 'string' || typeof turn.answer?.text !== 'string') return []
    const { answer } = turn
    const options = Array.isArray(answer.clarification_options)
      ? answer.clarification_options.filter((option) => typeof option === 'string' && option.trim()).slice(0, 16)
      : []
    return [{
      question: turn.question,
      suggestedQuestion: typeof turn.suggestedQuestion === 'string' ? turn.suggestedQuestion : null,
      answer: {
        text: answer.text,
        status: ['answer', 'clarify', 'refuse'].includes(answer.status) ? answer.status : 'answer',
        citations: (Array.isArray(answer.citations) ? answer.citations : []).flatMap(cleanCitation),
        ...(validId(answer.clarification_id) ? { clarification_id: answer.clarification_id } : {}),
        ...(options.length && answer.status === 'clarify' ? { clarification_options: options } : {}),
      },
    }]
  })
  const title = normalizeAgentTitle(chat.title)
  return { id: chat.id, runId, turns, ...(title ? { title } : {}) }
}

function cleanVersion(version) {
  if (!validId(version?.id)) return null
  return {
    id: version.id,
    status: statuses.has(version.status) ? version.status : 'saved',
    hasAgent: version.hasAgent === true,
    stored: version.stored === true,
    kind: version.kind === 'revision' ? 'revision' : 'initial',
    parentId: validId(version.parentId) ? version.parentId : null,
    approved: version.approved === true,
  }
}

export function cleanWorkspace(data) {
  const agents = (Array.isArray(data?.agents) ? data.agents : []).flatMap((agent) => {
    if (!validId(agent?.id) || !Array.isArray(agent.chats)) return []
    const versions = Array.isArray(agent.versions)
      ? agent.versions.map(cleanVersion).filter(Boolean)
      : [cleanVersion({ ...agent, approved: true })]
    if (!versions.length) return []
    const chats = agent.chats.flatMap((candidate) => {
      const runId = candidate?.runId ?? agent.id
      const chat = versions.some((version) => version.id === runId) && cleanChat(candidate, runId)
      return chat ? [chat] : []
    })
    const currentId = versions.some((version) => version.id === agent.currentId)
      ? agent.currentId : versions[0].id
    return [{
      id: agent.id,
      title: typeof agent.title === 'string' && agent.title.trim() ? agent.title : 'Saved agent',
      currentId,
      versions,
      chats,
    }]
  })
  const active = data?.active
  const owner = findAgent({ agents }, active?.runId)
  const chat = owner?.chats.find((item) => item.id === active?.chatId && item.runId === active?.runId)
  return {
    agents,
    active: chat ? { runId: active.runId, chatId: chat.id, view: validView(active.view) } : null,
  }
}

export function readWorkspace(storage, keys = workspaceStorageKeys()) {
  if (!keys) return emptyWorkspace
  try {
    const raw = storage.getItem(keys.session)
    if (raw) return cleanWorkspace(JSON.parse(raw))
    const previous = keys.previousRun ? storage.getItem(keys.previousRun) : null
    if (validId(previous)) {
      return workspaceReducer(emptyWorkspace, {
        type: 'add-agent', id: previous, title: 'Previous agent', status: 'saved', chatId: previous,
      })
    }
  } catch {
    // A damaged or unavailable browser session leaves the builder usable.
  }
  return emptyWorkspace
}

export function writeWorkspace(storage, workspace, keys = workspaceStorageKeys()) {
  if (!keys) return false
  try {
    storage.setItem(keys.session, JSON.stringify(workspace))
    if (keys.previousRun) storage.removeItem(keys.previousRun)
    return true
  } catch {
    return false
  }
}

export function agentTitle(brief) {
  const title = brief.trim().split(/[.!?\n]/, 1)[0]
    .replace(/^(?:please\s+)?(?:build|create|make|design)\s+(?:an?\s+)?/i, '')
    .trim()
  return shortTitle(title || 'New agent', maxAgentTitleLength)
}

export function normalizeAgentTitle(title) {
  if (typeof title !== 'string') return null
  const normalized = title.trim().replace(/\s+/g, ' ')
  return normalized && normalized.length <= maxAgentTitleLength && !/\p{Cc}/u.test(normalized)
    ? normalized : null
}

function shortTitle(text, maxLength) {
  const normalized = text.trim().replace(/\s+/g, ' ')
  return normalized.length > maxLength ? `${normalized.slice(0, maxLength - 1).trimEnd()}…` : normalized
}

export function chatTitle(chat) {
  const title = chat.title || chat.turns[0]?.question
  return title ? shortTitle(title, 55) : 'Untitled chat'
}

function updateAgent(workspace, agent, update) {
  if (!agent) return workspace
  const updated = update(agent)
  return updated === agent ? workspace : {
    ...workspace,
    agents: workspace.agents.map((item) => item.id === agent.id ? updated : item),
  }
}

function addChat(workspace, agent, runId, chatId) {
  return updateAgent(workspace, agent, (item) => ({
    ...item,
    chats: [{ id: chatId, runId, turns: [] }, ...item.chats],
  }))
}

function selectVersion(workspace, agent, action, reuseEmpty = false) {
  if (!agent) return workspace
  const existing = agent.chats.find((chat) => chat.runId === action.runId && (!reuseEmpty || !chat.turns.length))
  const chatId = existing?.id || action.chatId
  const next = existing ? workspace : addChat(workspace, agent, action.runId, chatId)
  return { ...next, active: { runId: action.runId, chatId, view: validView(action.view) } }
}

export function workspaceReducer(workspace, action) {
  const agent = findAgent(workspace, action.runId)
  const version = agent?.versions.find((item) => item.id === action.runId)
  switch (action.type) {
    case 'build':
      return workspace.active ? { ...workspace, active: null } : workspace
    case 'add-agent': {
      if (findAgent(workspace, action.id)) return workspace
      const next = {
        id: action.id, title: action.title, currentId: action.id,
        versions: [cleanVersion({ ...action, approved: true })],
        chats: [{ id: action.chatId, runId: action.id, turns: [] }],
      }
      return {
        agents: [next, ...workspace.agents],
        active: { runId: action.id, chatId: action.chatId, view: 'overview' },
      }
    }
    case 'rename-agent': {
      const savedAgent = workspace.agents.find((item) => item.id === action.agentId)
      const title = normalizeAgentTitle(action.title)
      return title ? updateAgent(workspace, savedAgent, (item) => (
        item.title === title ? item : { ...item, title }
      )) : workspace
    }
    case 'delete-agent': {
      const savedAgent = workspace.agents.find((item) => item.id === action.agentId)
      if (!canDeleteAgent(savedAgent)) return workspace
      return {
        agents: workspace.agents.filter((item) => item.id !== savedAgent.id),
        active: savedAgent.versions.some((item) => item.id === workspace.active?.runId)
          ? null : workspace.active,
      }
    }
    case 'add-revision': {
      if (!agent || findAgent(workspace, action.id)) return workspace
      const candidate = cleanVersion({ ...action, kind: 'revision', parentId: action.runId })
      const next = updateAgent(workspace, agent, (item) => ({
        ...item, versions: [...item.versions, candidate],
      }))
      return selectVersion(next, findAgent(next, candidate.id), {
        runId: candidate.id, chatId: action.chatId, view: action.view,
      })
    }
    case 'select-chat':
      return agent?.chats.some((item) => item.id === action.chatId && item.runId === action.runId)
        ? { ...workspace, active: { runId: action.runId, chatId: action.chatId, view: validView(action.view, 'chat') } }
        : workspace
    case 'select-version':
      return selectVersion(workspace, agent, action)
    case 'show':
      return workspace.active && agentViews.has(action.view)
        ? { ...workspace, active: { ...workspace.active, view: action.view } } : workspace
    case 'new-chat':
      return version?.hasAgent && version.status === 'completed'
        ? selectVersion(workspace, agent, { ...action, view: 'chat' }, true) : workspace
    case 'rename-chat': {
      const title = normalizeAgentTitle(action.title)
      const chat = agent?.chats.find((item) => item.runId === action.runId && item.id === action.chatId)
      if (!title || !chat || chat.title === title) return workspace
      return updateAgent(workspace, agent, (item) => ({
        ...item, chats: item.chats.map((entry) => entry === chat ? { ...entry, title } : entry),
      }))
    }
    case 'delete-chat': {
      const chat = agent?.chats.find((item) => item.runId === action.runId && item.id === action.chatId)
      if (!chat) return workspace
      const chats = agent.chats.filter((item) => item !== chat)
      const next = updateAgent(workspace, agent, (item) => ({ ...item, chats }))
      const active = workspace.active
      if (active?.runId !== chat.runId || active.chatId !== chat.id) return next
      const replacement = chats.find((item) => item.runId === chat.runId)
      if (replacement) return { ...next, active: { ...active, chatId: replacement.id } }
      if (validId(action.replacementChatId) && action.replacementChatId !== chat.id &&
          !chats.some((item) => item.id === action.replacementChatId)) {
        return selectVersion(next, findAgent(next, chat.runId), {
          runId: chat.runId, chatId: action.replacementChatId, view: 'overview',
        })
      }
      return { ...next, active: null }
    }
    case 'status': {
      const hasAgent = action.hasAgent ?? version?.hasAgent
      if (!version || (version.status === action.status && version.hasAgent === hasAgent)) return workspace
      return updateAgent(workspace, agent, (item) => ({
        ...item,
        versions: item.versions.map((entry) => entry.id === action.runId
          ? { ...entry, status: action.status, hasAgent } : entry),
      }))
    }
    case 'stored':
      if (!version || version.stored) return workspace
      return updateAgent(workspace, agent, (item) => ({
        ...item,
        versions: item.versions.map((entry) => entry.id === action.runId ? { ...entry, stored: true } : entry),
      }))
    case 'approve':
      return version?.kind === 'revision' && version.parentId === agent.currentId &&
        version.status === 'completed' && action.eligible === true
        ? updateAgent(workspace, agent, (item) => ({
          ...item, currentId: version.id,
          versions: item.versions.map((entry) => entry.id === version.id ? { ...entry, approved: true } : entry),
        })) : workspace
    case 'restored':
      return updateAgent(workspace, agent, (item) => ({
        ...item,
        versions: item.versions.map((entry) => entry.id === action.runId ? { ...entry, status: 'completed' } : entry),
        chats: item.chats.map((chat) => chat.runId === action.runId
          ? { ...chat, turns: chat.turns.map((turn) => {
            const { clarification_id: _expiredId, ...answer } = turn.answer
            return { ...turn, answer }
          }) } : chat),
      }))
    case 'add-turn': {
      const chat = agent?.chats.find((item) => item.runId === action.runId && item.id === action.chatId)
      if (!chat) return workspace
      return updateAgent(workspace, agent, (item) => ({
        ...item,
        chats: item.chats.map((entry) => entry === chat
          ? { ...entry, turns: [...entry.turns, action.turn] } : entry),
      }))
    }
    default:
      return workspace
  }
}
