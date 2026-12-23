// Position within the visible workspace determines the cue, independent of list length.
export const cascadeDuration = 320

export function rowFrames(position, direction, entering, width) {
  const t = Math.max(0, Math.min(1, position))
  const at = .215 + (direction === 1 ? t : 1 - t) * .305
  const scale = direction * (width < 510 ? .81 : 1)
  const pose = (offset, opacity, dy, tilt, easing = 'linear') => ({
    offset, opacity, easing,
    transform: `perspective(760px) translate3d(0,${dy * scale}px,0) rotateX(${tilt * scale}deg)`,
  })
  return entering ? [
    pose(0, 0, 13, -10),
    pose(at - .012, 0, 13, -10, 'cubic-bezier(.14,.6,.28,1)'),
    pose(at + .135, .96, 2.35, -1.7, 'cubic-bezier(.17,.75,.16,1)'),
    pose(at + .45, 1, 0, 0),
    pose(1, 1, 0, 0),
  ] : [
    pose(0, 1, 0, 0),
    pose(at - .18, 1, 0, 0, 'cubic-bezier(.48,.02,.74,.46)'),
    pose(at - .028, .28, -6, 6),
    pose(at, 0, -9, 8),
    pose(1, 0, -9, 8),
  ]
}

export function underlineFrames(from, to) {
  const line = (x, width) => ({ transform: `translateX(${x}px)`, width: `${width}px` })
  const middle = (from.x + from.width / 2 + to.x + to.width / 2) / 2
  const width = Math.min(1.46 * Math.max(from.width, to.width),
    Math.abs(from.x - to.x) * .44 + (from.width + to.width) / 2)
  const end = line(to.x, to.width)
  return [
    { ...line(from.x, from.width), easing: 'cubic-bezier(.38,.03,.59,.63)' },
    { ...line(middle - width / 2, width), offset: .295, easing: 'cubic-bezier(.13,.61,.24,1)' },
    { ...end, offset: .84 }, end,
  ]
}
