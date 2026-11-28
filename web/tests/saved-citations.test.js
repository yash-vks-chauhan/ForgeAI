import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readWorkspace, workspaceReducer, writeWorkspace } from '../src/workspace-session.js'

test('saved chats retain exact quoted whitespace and existing locator-only citations', () => {
  const records = new Map()
  const storage = {
    getItem: (key) => records.get(key),
    setItem: (key, value) => records.set(key, value),
    removeItem: (key) => records.delete(key),
  }
  let workspace = workspaceReducer(readWorkspace(storage), {
    type: 'add-agent', id: 'saved', title: 'Policy assistant', chatId: 'chat', status: 'completed',
  })
  const citations = [
    { id: 'first', name: 'borrowing.md', locator: 'words 1-220', excerpt: 'Policy text.\n\nSecond line.' },
    { id: 'second', name: 'rates.csv', locator: 'row 1', excerpt: 'Long preview', excerpt_truncated: true },
    { id: 'legacy', name: 'hours.md', locator: 'page 1' },
  ]
  workspace = workspaceReducer(workspace, {
    type: 'add-turn', runId: 'saved', chatId: 'chat',
    turn: {
      question: 'What is the policy?',
      suggestedQuestion: null,
      answer: { text: 'A cited reply.', status: 'answer', citations },
    },
  })
  assert.equal(writeWorkspace(storage, workspace), true)
  assert.deepEqual(readWorkspace(storage).agents[0].chats[0].turns[0].answer.citations, citations)
})
