import assert from 'node:assert/strict'
import test from 'node:test'
import { selectSuggestions } from '../src/suggestion-selection.js'

const reserve = ['First?', 'Second?', 'Third?', 'Fourth?', 'Fifth?']
  .map((question) => ({ question }))
const answered = (indexes) => indexes.map((index) => reserve[index])
const labels = ({ visible }) => visible.map(({ question }) => question)

test('keeps three visible and replaces a question with the next from the reserve', () => {
  assert.deepEqual(labels(selectSuggestions(reserve, [])), ['First?', 'Second?', 'Third?'])
  assert.deepEqual(labels(selectSuggestions(reserve, answered([1]))), ['First?', 'Third?', 'Fourth?'])
  assert.deepEqual(labels(selectSuggestions(reserve, answered([1, 0]))), ['Third?', 'Fourth?', 'Fifth?'])
  assert.deepEqual(labels(selectSuggestions(reserve, [
    { question: 'Edited first question?', suggestedQuestion: 'First?' },
  ])), ['Second?', 'Third?', 'Fourth?'])
})

test('keeps three verified choices while a depleted reserve is being replenished', () => {
  const whileRefilling = selectSuggestions(reserve.slice(0, 3), answered([0]))
  assert.equal(whileRefilling.unusedCount, 2)
  assert.deepEqual(labels(whileRefilling), ['Second?', 'Third?', 'First?'])
  assert.deepEqual(labels(selectSuggestions(reserve.slice(0, 4), answered([0]))), [
    'Second?', 'Third?', 'Fourth?',
  ])
  assert.deepEqual(labels(selectSuggestions(reserve, answered([0, 1, 2, 3, 4]))), [
    'First?', 'Second?', 'Third?',
  ])
})

test('keeps the available grounded questions when there are fewer than three', () => {
  assert.deepEqual(labels(selectSuggestions(reserve.slice(0, 2), answered([0]))), [
    'Second?', 'First?',
  ])
  assert.deepEqual(labels(selectSuggestions([], [])), [])
})
