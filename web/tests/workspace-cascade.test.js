import assert from 'node:assert/strict'
import test from 'node:test'
import { cascadeDuration, rowFrames, underlineFrames } from '../src/workspace-cascade.js'

test('Cascade uses one 320ms timeline and reverses the vertical order on the way back', () => {
  assert.equal(cascadeDuration, 320)
  for (const position of [-1, 0, .2, .5, .9, 1, 2]) {
    const forward = rowFrames(position, 1, false, 970)
    const backward = rowFrames(1 - position, -1, false, 970)
    assert.ok(Math.abs(forward[3].offset - backward[3].offset) < 1e-8)
    const arriving = rowFrames(position, 1, true, 970)
    assert.ok(Math.abs(arriving[1].offset - forward[3].offset + .012) < 1e-8)
    for (const frames of [forward, arriving]) {
      assert.equal(frames[0].offset, 0)
      assert.equal(frames.at(-1).offset, 1)
      assert.ok(frames.every((frame, i) => !i || frame.offset >= frames[i - 1].offset))
    }
  }
  assert.equal(rowFrames(0, 1, false, 970)[3].offset, .215)
  assert.equal(rowFrames(1, 1, false, 970)[3].offset, .52)
})

test('phone rows keep the same timing with shorter travel and smaller tilt', () => {
  const desktop = rowFrames(.4, 1, true, 510)
  const mobile = rowFrames(.4, 1, true, 509)
  const timing = frames => frames.map(({ offset, opacity, easing }) => ({ offset, opacity, easing }))
  assert.deepEqual(timing(mobile), timing(desktop))
  assert.equal(desktop[0].transform, 'perspective(760px) translate3d(0,13px,0) rotateX(-10deg)')
  assert.equal(mobile[0].transform, `perspective(760px) translate3d(0,${13 * .81}px,0) rotateX(${-10 * .81}deg)`)
  assert.equal(rowFrames(.4, -1, false, 800)[3].transform, 'perspective(760px) translate3d(0,9px,0) rotateX(-8deg)')
  assert.equal(mobile.at(-1).opacity, 1)
  assert.equal(mobile.at(-1).transform, 'perspective(760px) translate3d(0,0px,0) rotateX(0deg)')
})

test('the underline stretches during travel and holds at the actual destination width', () => {
  const from = { x: 12, width: 80 }
  const to = { x: 232, width: 100 }
  const line = underlineFrames(from, to)
  assert.equal(line[1].offset, .295)
  assert.equal(line[1].width, '146px')
  assert.equal(line[1].transform, 'translateX(94px)')
  assert.deepEqual(line[1], underlineFrames(to, from)[1])
  assert.deepEqual(line[2], { offset: .84, ...line[3] })
  assert.deepEqual(line[3], { transform: 'translateX(232px)', width: '100px' })
})
