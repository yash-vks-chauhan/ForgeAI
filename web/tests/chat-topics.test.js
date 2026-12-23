import assert from 'node:assert/strict'
import test from 'node:test'
import { questionTopics, topicLinks } from '../src/chat-topics.js'

const topicsFor = (...questions) => questionTopics(questions.map(question => ({ question })))
const linked = (text, topics) => topicLinks(text, topics).map(({ start, end, question }) =>
  [text.slice(start, end), question])

const returns = 'Where do I return an activity kit?'
const fees = 'What are the late fees for an activity kit?'
const limits = 'How many books can an Adult cardholder borrow at once?'
const topics = topicsFor(returns, fees, limits)

test('topics retain the exact verified questions and order', () => {
  assert.deepEqual(topics, [
    { label: 'Returns', kind: 'tray', question: returns },
    { label: 'Late fees', kind: 'clock', question: fees },
    { label: 'Book limits', kind: 'books', question: limits },
  ])
  assert.deepEqual(topicsFor(), [])
  assert.deepEqual(topicLinks('An activity kit.', []), [])
})

test('similar questions use distinct subjects instead of repeating the intent', () => {
  const similar = topicsFor('Where do I return a tablet?', 'Where do I return a camera?', 'Where do I return a microphone?')
  assert.deepEqual(similar.map(topic => topic.label), ['Tablet', 'Camera', 'Microphone'])
  const [application] = topicsFor('How do I apply for an Adult card?')
  assert.equal(application.label, 'Card application')
})

test('matches the latest reply by offset including emphasis, repeated words and paragraphs', () => {
  const text = '📚 Borrow an activity kit for **seven calendar days**.\n\nActivity kits do not count against the book limit.'
  assert.deepEqual(linked(text, topics), [
    ['activity kit', returns], ['seven calendar days', fees], ['book limit', limits],
  ])
  assert.deepEqual(linked('An activity kit. Wait seven days for your receipt.', topics), [['activity kit', returns]])
  assert.deepEqual(linked('Activity kit, activity kit, activity kit.', topics), [['Activity kit', returns]])
})

test('matches complete terms without inventing questions or linking unrelated dates', () => {
  assert.deepEqual(linked('An adult may borrow a card for 14 days.', topics), [])
  assert.deepEqual(linked('The bookkeeping returnsheet covers 10 days.', topics), [])
  assert.deepEqual(linked('The book **limit** is six.', topicsFor(limits)), [])
  const renew = 'Can an Adult cardholder renew a book once?'
  assert.deepEqual(linked('It can be renewed only once.', topicsFor(renew)), [['renewed', renew]])
})

test('other agents retain product codes, accented characters and non-Latin text', () => {
  const sku = 'Which filters fit MTU-1213-X7?'
  const french = 'Où est la bibliothèque?'
  const hindi = 'सदस्यता कैसे मिलेगी?'
  const other = topicsFor(sku, french, hindi)
  assert.deepEqual(linked('MTU-1213-X70, MTU-1213-X7. Bibliothèque. सदस्यता', other), [
    ['MTU-1213-X7', sku], ['Bibliothèque', french], ['सदस्यता', hindi],
  ])
})
