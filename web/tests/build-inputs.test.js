import assert from 'node:assert/strict'
import test from 'node:test'
import { maxSourceBytes, maxUploadBytes, uploadSizeError, validateSourceSelection } from '../src/build-inputs.js'

const source = (name, size = 1024) => ({ name, size })

test('checks supported source names, duplicates, emptiness and size in a new selection', () => {
  const previous = [source('policy.PDF')]
  const incoming = [
    source('Policy.pdf'), source('empty.txt', 0), source('tables.csv', maxSourceBytes + 1),
    source('configuration.json'), source('folder/policy.md'), source('a'.repeat(199) + '.md'),
  ]
  const errors = validateSourceSelection(previous, incoming, '')
  assert.equal(errors.length, incoming.length)
  assert.match(errors[0], /distinct filename/)
  assert.match(errors[1], /empty/)
  assert.match(errors[2], /5 MB or smaller/)
  assert.match(errors[3], /forgeai-sources\.json/)
  assert.deepEqual(validateSourceSelection(previous, [source('forgeai-sources.json'), source('lease.md')], ''), [])
})

test('checks upload limits across the selected and incoming batches', () => {
  const previous = Array.from({ length: 12 }, (_, index) => source(`${index}.txt`))
  assert.match(validateSourceSelection(previous, [source('extra.txt')], '')[0], /12 files/)

  const files = [source('one.pdf', maxSourceBytes), source('two.pdf', maxSourceBytes), source('three.pdf', maxUploadBytes - maxSourceBytes * 2 - 2)]
  assert.equal(uploadSizeError(files.slice(0, 2), 'a'), null)
  assert.match(uploadSizeError(files, 'é'), /full upload/)
  assert.match(validateSourceSelection(files.slice(0, 2), files.slice(2), 'é')[0], /full upload/)
})
