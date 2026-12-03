import { useId, useMemo, useRef, useState } from 'react'
import { BookOpen, ChevronDown, Ellipsis, ListChecks, LogOut, MessageCircle, Moon, Pencil, Plus, Sun, Trash2, UserRound } from 'lucide-react'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuRadioGroup, DropdownMenuRadioItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/dropdown-menu'
import { Sidebar, SidebarContent, SidebarFooter, SidebarHeader, SidebarProvider } from '@/components/ui/sidebar'
import { Message01Icon } from '@hugeicons/core-free-icons'
import { Mark } from './Brand.jsx'
import { BranchedHistory } from './BranchedHistory.jsx'
import { canDeleteAgent, chatTitle, maxAgentTitleLength, normalizeAgentTitle } from './workspace-session.js'
import { agentIdentity } from './agent-identity.js'
import { HistorySkeleton } from './LoadingSkeleton.jsx'

function agentStatus(version) {
  if (version?.status === 'running') return 'Building'
  if (version?.status === 'expired') return 'Expired'
  if (version?.status === 'failed') return 'Build failed'
  if (version?.status === 'completed' && !version.hasAgent) return 'No chat agent'
  return null
}

function HistoryOptions({ kind, title, onRename, onDelete, onNewChat, onBuildResults, onDeleted }) {
  const [panel, setPanel] = useState(null)
  const [draft, setDraft] = useState('')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const optionsButton = useRef(null)
  const input = useRef(null)
  const cancelDelete = useRef(null)
  const inputId = useId()
  const errorId = useId()
  const kindName = kind === 'agent' ? 'Agent' : 'Chat'

  function closePanel() {
    setPanel(null)
    setError('')
    optionsButton.current?.focus()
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

  function selectPanel(next) {
    setError('')
    if (next === 'rename') setDraft(title)
    setPanel(next)
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button ref={optionsButton} type="button" size="icon-xs" variant="ghost" className="history-options-toggle"
            aria-label={`${kindName} options for ${title}`}><Ellipsis aria-hidden="true" /></Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent className="workspace-menu" align="end">
          {kind === 'agent' && <>
            <DropdownMenuItem disabled={!onNewChat} onSelect={onNewChat}><MessageCircle aria-hidden="true" />New chat</DropdownMenuItem>
            <DropdownMenuItem onSelect={onBuildResults}><ListChecks aria-hidden="true" />Build results</DropdownMenuItem>
          </>}
          <DropdownMenuItem disabled={!onRename} onSelect={() => selectPanel('rename')}><Pencil aria-hidden="true" />Rename {kind}</DropdownMenuItem>
          <DropdownMenuItem disabled={!onDelete} onSelect={() => selectPanel('delete')}><Trash2 aria-hidden="true" />Delete {kind}</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={Boolean(panel)} onOpenChange={(open) => { if (!open && !pending) closePanel() }}>
        <DialogContent className="forge-modal" showCloseButton={!pending}
          onOpenAutoFocus={(event) => {
            event.preventDefault()
            if (panel === 'rename') { input.current?.focus(); input.current?.select() }
            else cancelDelete.current?.focus()
          }}
          onCloseAutoFocus={(event) => {
            event.preventDefault()
            optionsButton.current?.focus()
          }}>
          <DialogHeader>
            <DialogTitle>{panel === 'rename' ? `Rename ${kind}` : `Delete this ${kind}?`}</DialogTitle>
            <DialogDescription>{panel === 'rename' ? 'Choose a name for this saved entry.'
              : `This removes the ${kind} from this browser.${kind === 'agent' ? ' Its versions and chats will also be removed.' : ''}`}</DialogDescription>
          </DialogHeader>
          {panel === 'rename' ? (
            <form className="history-rename-form" onSubmit={submitRename}>
              <label htmlFor={inputId}>{kindName} name</label>
              <input ref={input} id={inputId} value={draft} maxLength={maxAgentTitleLength}
                readOnly={pending} required aria-invalid={Boolean(error && !normalizeAgentTitle(draft))}
                aria-describedby={error ? errorId : undefined}
                onChange={(event) => { setDraft(event.target.value); setError('') }} />
              {error && <p id={errorId} role="alert" className="history-action-error">{error}</p>}
              <DialogFooter>
                <Button type="button" variant="outline" disabled={pending} onClick={closePanel}>Cancel</Button>
                <Button type="submit" disabled={pending}>{pending ? 'Saving…' : 'Save name'}</Button>
              </DialogFooter>
            </form>
          ) : (
            <>
              {error && <p role="alert" className="history-action-error">{error}</p>}
              <DialogFooter>
                <Button type="button" variant="outline" ref={cancelDelete} disabled={pending} onClick={closePanel}>Cancel</Button>
                <Button type="button" disabled={pending} onClick={confirmDelete}>{pending ? 'Deleting…' : `Delete ${kind}`}</Button>
              </DialogFooter>
            </>
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}

function AgentOptions({ agent, deletionDisabled, onSelectAgent, onRename, onDeleteAgent, onAgentNewChat, onDeleted }) {
  const current = agent.versions.find((version) => version.id === agent.currentId)
  const canDelete = !deletionDisabled && canDeleteAgent(agent)
  const canStartChat = current?.status === 'completed' && current.hasAgent

  async function renameAgent(title) {
    const saved = await onRename(agent.id, title)
    return saved === true || saved?.agents.some((item) => item.id === agent.id && item.title === title)
  }

  async function deleteAgent() {
    const saved = await onDeleteAgent(agent.id)
    return saved === true || (Array.isArray(saved?.agents) && !saved.agents.some((item) => item.id === agent.id))
  }

  return (
    <HistoryOptions kind="agent" title={agent.title}
      onRename={onRename && renameAgent}
      onDelete={canDelete && onDeleteAgent ? deleteAgent : undefined}
      onNewChat={canStartChat && onAgentNewChat ? () => onAgentNewChat(agent.id) : undefined}
      onBuildResults={() => onSelectAgent(agent.currentId)}
      onDeleted={onDeleted} />
  )
}

function ChatOptions({ chat, onRenameChat, onDeleteChat, onDeleted }) {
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
    <HistoryOptions kind="chat" title={chat.title || chatTitle(chat)}
      onRename={onRenameChat && renameChat}
      onDelete={onDeleteChat && deleteChat}
      onDeleted={onDeleted} />
  )
}

const agentKey = (agent) => `agent:${agent.id}`
const chatKey = (chat) => `chat:${chat.runId}:${chat.id}`

function WorkspaceHistory({
  agents, active, deletionDisabled, onSelectAgent, onSelectChat, onRename,
  onRenameChat, onDeleteAgent, onDeleteChat, onAgentNewChat, onDeleted,
}) {
  const { items, chats } = useMemo(() => {
    const chats = new Map()
    const items = agents.map((agent) => ({
      value: agentKey(agent),
      label: agentIdentity(agent.title).title,
      title: agent.title,
      status: agentStatus(agent.versions.find(({ id }) => id === agent.currentId)),
      children: agent.chats
        .filter((chat) => chat.turns.length > 0 || (chat.id === active?.chatId && chat.runId === active?.runId))
        .map((chat) => {
          const value = chatKey(chat)
          const label = chatTitle(chat)
          chats.set(value, chat)
          return { value, label, title: chat.title || chat.turns[0]?.question || label, icon: Message01Icon }
        }),
    }))
    return { items, chats }
  }, [agents, active?.chatId, active?.runId])

  const activeAgent = agents.find((agent) => agent.versions.some(({ id }) => id === active?.runId))
  const activeGroup = activeAgent ? agentKey(activeAgent) : null
  const activeRow = active?.view === 'chat' ? chatKey({ runId: active.runId, id: active.chatId }) : activeGroup

  const actions = new Map()
  for (const agent of agents) {
    actions.set(agentKey(agent), <AgentOptions agent={agent} deletionDisabled={deletionDisabled} onSelectAgent={onSelectAgent}
      onRename={onRename} onDeleteAgent={onDeleteAgent} onAgentNewChat={onAgentNewChat} onDeleted={onDeleted} />)
  }
  for (const [key, chat] of chats) {
    actions.set(key, <ChatOptions chat={chat} onRenameChat={onRenameChat}
      onDeleteChat={deletionDisabled ? undefined : onDeleteChat} onDeleted={onDeleted} />)
  }

  function select(key) {
    const chat = chats.get(key)
    if (chat) onSelectChat(chat.runId, chat.id)
    else {
      const agent = agents.find((item) => agentKey(item) === key)
      if (agent) onSelectAgent(agent.currentId)
    }
  }
  return <BranchedHistory items={items} active={activeRow} activeGroup={activeGroup} onSelect={select} actions={actions} />
}

function ProfileMenu({ account, onSignIn, onSignOut, signingOut, dark, onThemeChange }) {
  return (
    <SidebarFooter className="history-account">
      {onSignIn && (
        <Button type="button" variant="ghost" className="forge-sign-in guest-sign-in" onClick={onSignIn}>
          <span className="account-icon"><UserRound aria-hidden="true" /></span>Sign in
        </Button>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          {onSignIn ? (
            <Button type="button" variant="ghost" size="icon-sm" className="profile-options" aria-label="Account options" title="Appearance">
              <Ellipsis aria-hidden="true" />
            </Button>
          ) : (
            <Button type="button" variant="ghost" className="forge-sign-in profile-trigger" aria-label="Account options">
              <span className="account-icon">{account ? <Mark size={17} /> : <Sun aria-hidden="true" />}</span>
              <span className="account-name">{account ? account.name || 'Signed in' : 'Appearance'}</span>
              <span className="profile-ellipsis"><Ellipsis size={16} aria-hidden="true" /></span>
            </Button>
          )}
        </DropdownMenuTrigger>
        <DropdownMenuContent side="top" align="end" className="workspace-menu">
          <DropdownMenuRadioGroup aria-label="Color theme" value={dark ? 'dark' : 'light'}
            onValueChange={(mode) => { if ((mode === 'dark') !== dark) onThemeChange() }}>
            <DropdownMenuRadioItem value="light"><Sun aria-hidden="true" />Light mode</DropdownMenuRadioItem>
            <DropdownMenuRadioItem value="dark"><Moon aria-hidden="true" />Dark mode</DropdownMenuRadioItem>
          </DropdownMenuRadioGroup>
          {account && <>
            <DropdownMenuSeparator />
            <DropdownMenuItem disabled={signingOut} onSelect={onSignOut}>
              <LogOut aria-hidden="true" />{signingOut ? 'Signing out…' : 'Sign out'}
            </DropdownMenuItem>
          </>}
        </DropdownMenuContent>
      </DropdownMenu>
    </SidebarFooter>
  )
}

export function WorkspaceSidebar({
  agents, active, historyLocked, loading, canStartChat, sampleOpen, buildOpen, deletionDisabled, onSample, onBuild, onNewChat,
  onSelectAgent, onSelectChat, onRename, onRenameChat, onDeleteAgent, onDeleteChat, onAgentNewChat,
  onSignIn, account, onSignOut, signingOut, dark, onThemeChange,
}) {
  const historyHeading = useRef(null)
  const selectedAgent = useRef(null)
  const eligible = historyLocked || loading ? [] : agents.filter((agent) =>
    agent.versions.some((version) => version.id === agent.currentId && version.status === 'completed' && version.hasAgent))
  const defaultAgent = eligible[0]

  return (
    <SidebarProvider className="!min-h-0">
      <Sidebar collapsible="none">
        <SidebarHeader className="history-header">
          <div className="history-compose">
            <Button type="button" variant="ghost" className="history-new-chat" disabled={!canStartChat && !defaultAgent}
              onClick={canStartChat ? onNewChat : () => onAgentNewChat(defaultAgent.id)}>
              <Plus aria-hidden="true" />New chat
            </Button>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button type="button" variant="ghost" className="history-choose-agent" disabled={!eligible.length}
                  aria-label="Choose an agent for a new chat" title="Choose an agent"><ChevronDown aria-hidden="true" /></Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="workspace-menu" onCloseAutoFocus={(event) => {
                if (!selectedAgent.current) return
                event.preventDefault()
                onAgentNewChat(selectedAgent.current)
                selectedAgent.current = null
              }}>
                {eligible.map((agent) => {
                  const { title, Icon } = agentIdentity(agent.title)
                  return <DropdownMenuItem key={agent.id} onSelect={() => { selectedAgent.current = agent.id }}>
                    <Icon aria-hidden="true" />{title}
                  </DropdownMenuItem>
                })}
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
        </SidebarHeader>
        <SidebarContent className="history-group">
          <nav aria-label="Saved agents">
            <div className="history-section-heading">
              <h2 className="history-heading" ref={historyHeading} tabIndex={-1}>Agents</h2>
              <Button type="button" variant="ghost" size="icon-sm" className="history-new-agent" onClick={onBuild}
                aria-label="New agent" title="New agent" aria-current={buildOpen ? 'page' : undefined}><Plus aria-hidden="true" /></Button>
            </div>
            {loading ? <HistorySkeleton /> : historyLocked ? <p className="history-empty">Sign in to open saved agents and chats.</p>
              : !agents.length ? <p className="history-empty">Build an agent to start a conversation.</p> : (
              <WorkspaceHistory agents={agents} active={active} deletionDisabled={deletionDisabled}
                onSelectAgent={onSelectAgent} onSelectChat={onSelectChat} onRename={onRename} onRenameChat={onRenameChat}
                onDeleteAgent={onDeleteAgent} onDeleteChat={onDeleteChat} onAgentNewChat={onAgentNewChat}
                onDeleted={() => historyHeading.current?.focus()} />
            )}
          </nav>
        </SidebarContent>
        {!agents.length && (
          <Button type="button" variant="ghost" size="sm" className="sidebar-example" onClick={onSample}
            aria-current={sampleOpen ? 'page' : undefined}><BookOpen aria-hidden="true" />Try a sample</Button>
        )}
        <ProfileMenu account={account} onSignIn={onSignIn} onSignOut={onSignOut} signingOut={signingOut}
          dark={dark} onThemeChange={onThemeChange} />
      </Sidebar>
    </SidebarProvider>
  )
}
