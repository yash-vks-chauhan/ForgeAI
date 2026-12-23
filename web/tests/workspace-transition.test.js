import assert from 'node:assert/strict'
import test from 'node:test'
import { arcDuration, arcEasing, arcFrames, lensSweep, underlineFrames } from '../src/workspace-transition.js'

const phone = { left: 0, top: 98, width: 390, height: 746, span: 390 }
const desktop = { left: 248, top: 105, width: 1192, height: 795, span: 886 }
const chat = { left: 511, top: 105, width: 666, height: 795 }
const details = { left: 359, top: 151, width: 970, height: 610 }

test('Arc rotates the two views in opposite directions around one workspace center', () => {
  assert.equal(arcDuration, 395)
  assert.equal(arcEasing, 'cubic-bezier(.32,.025,.18,1)')
  for (const direction of [-1, 1]) {
    const leaving = arcFrames(desktop, chat, direction, false)
    const arriving = arcFrames(desktop, details, direction, true)
    assert.equal(leaving[0].transformOrigin, '333px 397.5px')
    assert.equal(arriving[0].transformOrigin, '485px 351.5px')
    assert.ok(leaving.at(-1).transform.includes(`rotateY(${-23 * direction}deg)`))
    assert.ok(arriving[0].transform.includes(`rotateY(${23 * direction}deg)`))
    assert.equal(leaving[0].transform, arriving.at(-1).transform)
    assert.equal(arriving[0].opacity, 0)
    assert.equal(leaving.at(-1).opacity, 0)
    assert.deepEqual(arriving.map(frame => frame.offset), [0, .24, 1])
    assert.equal(arriving.at(-1).opacity, 1)
  }
})

test('a compact view keeps the preview angle and settles at natural size', () => {
  const entering = arcFrames(phone, phone, 1, true)
  assert.equal(entering.length, 2)
  assert.match(entering[0].transform, /^perspective\(1250px\).*rotateY\(29deg\).*scale\(0.9835\)$/)
  assert.match(entering[1].transform, /rotateY\(0deg\).*scale\(1\)$/)
  assert.equal(entering[0].opacity, .69)
  assert.equal(arcFrames(phone, phone, 1, false).at(-1).opacity, .49)
})

test('the Lens sweep starts beneath the selected tab and covers every visible corner', () => {
  for (const [tab, x] of [[275, 0], [600, 89], [1240, 666]]) {
    const { maskImage, frames } = lensSweep(desktop, chat, tab)
    assert.ok(maskImage.includes(`circle at ${x}px 0`))
    const [start, end] = frames.map(frame => parseFloat(frame['--workspace-lens-radius']))
    assert.ok(start < 0)
    assert.ok(end > Math.hypot(Math.max(x, chat.width - x), chat.height))
  }
})

test('the underline travels directly between the measured tab positions', () => {
  assert.deepEqual(underlineFrames({ x: 12, width: 80 }, { x: 232, width: 100 }), [
    { transform: 'translateX(12px)', width: '80px' },
    { transform: 'translateX(232px)', width: '100px' },
  ])
})
