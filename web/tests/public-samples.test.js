import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { publicSamples } from '../src/public-samples.js'

const read = (path) => readFileSync(new URL(`../../${path}`, import.meta.url), 'utf8')

test('the sample answers cite exact excerpts from the shipped source documents', () => {
  for (const [id, folder] of [['paperbridge', 'library'], ['spares', 'ship-spares']]) {
    for (const sampleCase of publicSamples[id].cases) {
      for (const { file, excerpt } of sampleCase.sources) {
        assert.ok(read(`examples/${folder}/docs/${file}`).includes(excerpt), `${sampleCase.id}: ${file}`)
      }
    }
  }
  const missingHours = publicSamples.paperbridge.cases.find(({ id }) => id === 'hours')
  const requirements = JSON.parse(read('artifacts/library-completed/requirements.json'))
  assert.ok(requirements.topics.some(({ topic, status }) => /opening hours/i.test(topic) && status === 'unsupported'))
  assert.equal(missingHours.sources.length, 0)
  assert.match(missingHours.followUp, /branch schedule/)
})

test('the ship-spares samples preserve the audited quotes, clarification, and revision result', () => {
  const [original, overlap, replacement] = publicSamples.spares.cases
  for (const [sampleCase, state] of [[original, 'original'], [replacement, 'approved-revision']]) {
    const recorded = JSON.parse(read(`artifacts/ship-spares/${state}/quote-chat.json`))
    const [, price] = /Quote subtotal: (USD \d+)/.exec(recorded.text)
    assert.match(sampleCase.reply, new RegExp(price))
  }

  const unresolved = JSON.parse(read('artifacts/ship-spares/unresolved/quote-chat.json'))
  assert.equal(unresolved.status, 'clarify')
  assert.match(overlap.reply, /Which catalogue revision is approved/)
  assert.doesNotMatch(overlap.reply, /subtotal/)
  assert.deepEqual(overlap.sources.map(({ file }) => file), ['saltmere-r1.csv', 'saltmere-r2.csv'])

  const replay = JSON.parse(read('artifacts/ship-spares/approved-revision/regression.json'))
  assert.ok(Object.values(replay.stale_quote_expectations).flat().some(({ part_number }) => part_number === 'SP-042'))
  assert.deepEqual(replay.regressions, [])
  assert.match(replacement.followUp, /zero new failures on cases with current expectations/)
})
