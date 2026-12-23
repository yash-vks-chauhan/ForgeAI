import assert from 'node:assert/strict'
import test from 'node:test'
import { answerWithSources, chatSources, citedPassage } from '../src/chat-answer.js'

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

test('counts distinct files in citation order without losing passages or changing copied references', () => {
  const citations = [
    { id: 'a1', name: 'north/policy.md', locator: 'words 1-220' },
    { id: 'b1', name: 'south/policy.md', locator: 'words 1-220' },
    { id: 'a2', name: 'north/policy.md', locator: 'words 200-310' },
    { id: 'tool:calculator', name: 'Calculator', locator: 'Tool result', excerpt: '2 + 1 = 3' },
  ]
  const manifest = [{ id: 'file-a', path: 'north/policy.md' }, { id: 'file-c', path: 'Calculator' }]
  const { files, tools } = chatSources(citations, manifest)
  assert.deepEqual(files.map(file => file.name), ['north/policy.md', 'south/policy.md'])
  assert.deepEqual(files[0].passages, [citations[0], citations[2]])
  assert.equal(files[0].file.id, 'file-a')
  assert.equal(files[1].file, undefined)
  assert.equal(tools[0].file, undefined)
  assert.deepEqual(tools[0].passages, [citations[3]])
  assert.equal(answerWithSources({ text: 'Answer', citations }).split('\n').at(-2), '- north/policy.md, words 200-310')
  assert.equal(chatSources([...citations, { id: 'c1', name: 'rates.csv', locator: 'row 2' }], manifest).files.length, 3)
})

test('a repeated exact phrase highlights the relevant section of the cited text', () => {
  const body = 'An Adult cardholder can borrow one activity kit for seven calendar days.'
  const excerpt = ['## Books', 'A visitor may borrow two books for seven calendar days.', '## Activity kits', body].join('\r\n\r\n')
  const passage = citedPassage({ name: 'borrowing.md', excerpt }, 'An Adult cardholder can borrow one activity kit for **seven calendar days**.')
  assert.equal(passage.heading, 'Activity kits')
  assert.equal(passage.body, body)
  assert.equal(passage.phrase, 'seven calendar days')
  assert.equal(passage.body.slice(passage.start, passage.start + passage.phrase.length), passage.phrase)
})

test('preserves literal data and skips highlighting absent phrases or partial numbers', () => {
  const source = { name: 'prices.csv', excerpt: 'id: 17\n\nprice:  80' }
  assert.deepEqual(citedPassage(source, 'Item **7**'), { body: source.excerpt })
  assert.equal(citedPassage({ name: 'missing.md' }, 'A claim').body, '')
  const saved = { name: 'policy.md', excerpt: '## Office hours\n\nCheck at the desk.' }
  const passage = citedPassage(saved, 'The desk closes at **4 pm**.')
  assert.equal(passage.body, 'Check at the desk.')
  assert.equal(passage.phrase, undefined)
})

test('prefers the requested card over other cards mentioned in the reply', () => {
  const source = { name: 'membership.md', excerpt: '## Eligibility\n\nAn Adult card is free.\n\nA Visitor card permits book borrowing.' }
  const passage = citedPassage(source, 'An Adult card supports book borrowing. Visitor cards have restrictions.', 'What can I borrow on an Adult card?')
  assert.equal(passage.body, 'An Adult card is free.')
  assert.equal(passage.phrase, undefined)
})
