import assert from 'node:assert/strict'
import { test } from 'node:test'
import { agentTitle, chatTitle, readWorkspace, workspaceReducer, writeWorkspace } from '../src/workspace-session.js'

function storage(initial = {}) {
  const values = new Map(Object.entries(initial))
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  }
}

function build(workspace, id, title) {
  const withAgent = workspaceReducer(workspace, {
    type: 'add-agent', id, title, chatId: `${id}-first`, status: 'running',
  })
  return workspaceReducer(withAgent, { type: 'status', runId: id, status: 'completed', hasAgent: true })
}

const bookReturn = {
  question: 'Where can I return a book?',
  suggestedQuestion: 'Where can I return a book?',
  answer: {
    text: 'Use the return slot at any branch.', status: 'answer',
    citations: [{ id: 'borrowing', name: 'borrowing.md', locator: 'text:1' }],
  },
}

test('chats stay grouped by agent and late replies go to the originating chat', () => {
  let workspace = build(readWorkspace(storage()), 'library', 'Library assistant')
  workspace = workspaceReducer(workspace, { type: 'show', view: 'chat' })
  workspace = workspaceReducer(workspace, { type: 'build' })
  assert.equal(workspace.active, null)
  workspace = build(workspace, 'rental', 'Rental assistant')

  workspace = workspaceReducer(workspace, {
    type: 'add-turn', runId: 'library', chatId: 'library-first', turn: bookReturn,
  })
  assert.equal(workspace.active.runId, 'rental')
  assert.deepEqual(workspace.agents.map((agent) => agent.title), ['Rental assistant', 'Library assistant'])
  assert.deepEqual(workspace.agents[0].chats[0].turns, [])
  assert.equal(chatTitle(workspace.agents[1].chats[0]), bookReturn.question)

  workspace = workspaceReducer(workspace, { type: 'new-chat', runId: 'library', chatId: 'library-second' })
  assert.deepEqual(workspace.active, { runId: 'library', chatId: 'library-second', view: 'chat' })
  assert.deepEqual(workspace.agents[1].chats.map((chat) => chat.turns), [[], [bookReturn]])
  workspace = workspaceReducer(workspace, { type: 'new-chat', runId: 'library', chatId: 'unused' })
  assert.equal(workspace.active.chatId, 'library-second')
  assert.equal(workspace.agents[1].chats.length, 2)
})

test('refresh restores the selected view, citations and clarification in the right chat', () => {
  const session = storage()
  const turn = {
    question: 'When is it due?', suggestedQuestion: null,
    answer: { ...bookReturn.answer, text: 'A book or an activity kit?', status: 'clarify', clarification_id: 'token_1' },
  }
  let workspace = build(readWorkspace(session), 'library', agentTitle('Build a library assistant. Cite sources.'))
  workspace = workspaceReducer(workspace, { type: 'add-turn', runId: 'library', chatId: 'library-first', turn })
  workspace = workspaceReducer(workspace, { type: 'show', view: 'chat' })
  assert.equal(writeWorkspace(session, workspace), true)
  assert.deepEqual(readWorkspace(session), workspace)
  assert.equal(readWorkspace(session).agents[0].title, 'library assistant')
})

test('expired runs keep their transcripts and cannot open a new chat', () => {
  let workspace = build(readWorkspace(storage()), 'library', 'Library assistant')
  workspace = workspaceReducer(workspace, { type: 'add-turn', runId: 'library', chatId: 'library-first', turn: bookReturn })
  workspace = workspaceReducer(workspace, { type: 'status', runId: 'library', status: 'expired' })
  assert.deepEqual(workspace.agents[0].chats[0].turns, [bookReturn])
  assert.strictEqual(workspaceReducer(workspace, { type: 'new-chat', runId: 'library', chatId: 'unused' }), workspace)
})

test('the last saved run migrates and invalid or unavailable storage falls back to the builder', () => {
  const session = storage({ 'forgeai.activeRun': 'previous' })
  const previous = readWorkspace(session)
  assert.deepEqual(previous.active, { runId: 'previous', chatId: 'previous', view: 'overview' })
  assert.equal(previous.agents[0].versions[0].status, 'saved')
  assert.equal(writeWorkspace(session, previous), true)
  assert.equal(session.getItem('forgeai.activeRun'), null)
  assert.deepEqual(readWorkspace(storage({ 'forgeai.workspace.v1': '{' })), { agents: [], active: null })
  assert.deepEqual(readWorkspace(null), { agents: [], active: null })
  assert.equal(writeWorkspace(null, previous), false)
})

test('a revision keeps its own drafts and cannot replace another revision without a comparison', () => {
  let workspace = build(readWorkspace(storage()), 'library', 'Library')
  for (const runId of ['version2', 'other-draft']) {
    workspace = workspaceReducer(workspace, {
      type: 'add-revision', runId: 'library', id: runId, chatId: runId, status: 'running',
    })
    workspace = workspaceReducer(workspace, { type: 'status', runId, status: 'completed', hasAgent: true })
  }
  assert.equal(workspace.agents[0].currentId, 'library')
  assert.strictEqual(workspaceReducer(workspace, { type: 'approve', runId: 'version2', eligible: false }), workspace)
  workspace = workspaceReducer(workspace, { type: 'approve', runId: 'version2', eligible: true })
  assert.equal(workspace.agents[0].currentId, 'version2')
  assert.strictEqual(workspaceReducer(workspace, { type: 'approve', runId: 'other-draft', eligible: true }), workspace)
  assert.deepEqual(workspace.agents[0].versions.map((version) => version.id), ['library', 'version2', 'other-draft'])
})
