import assert from 'node:assert/strict'
import test from 'node:test'
import { answerWithSources } from '../src/chat-answer.js'

test('copies a multiline answer with ordinary, expanded, and tool source references', () => {
  assert.equal(answerWithSources({
    text: 'Borrowing limit\nThree books.',
    citations: [
      { name: 'policy.pdf', locator: 'page 3' },
      { name: 'rates.csv', locator: 'row 2', excerpt: 'Underlying source material' },
      { name: 'Calculator', locator: 'Tool result', excerpt: '1 + 2 = 3' },
    ],
  }), 'Borrowing limit\nThree books.\n\nSources\n- policy.pdf, page 3\n- rates.csv, row 2\n- Calculator, Tool result')
})

test('copies a reply without an empty sources section', () => {
  assert.equal(answerWithSources({
    text: 'Which activity kit do you mean?',
    citations: [],
  }), 'Which activity kit do you mean?')
})
