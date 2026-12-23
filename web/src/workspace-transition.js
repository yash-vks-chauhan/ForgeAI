export const arcDuration = 395
export const arcEasing = 'cubic-bezier(.32,.025,.18,1)'
export const lensEasing = 'cubic-bezier(.27,.19,.32,1)'

export function underlineFrames(from, to) {
  return [from, to].map(({ x, width }) => ({ transform: `translateX(${x}px)`, width: `${width}px` }))
}

// Fit adjacent faces to the same arc, even when the panels have different
// content widths. The eye and the pivot both belong to the visible workspace.
export function arcFrames(stage, rect, direction, entering) {
  const angle = stage.width < 500 ? 29 : 23
  const radius = stage.span / (2 * Math.tan(angle * Math.PI / 360))
  const perspective = Math.max(1250, stage.span * 2.12)
  const centerX = stage.left + stage.width / 2 - rect.left
  const centerY = stage.top + stage.height / 2 - rect.top
  const pose = (t, fade = 1) => ({
    transformOrigin: `${centerX}px ${centerY}px`,
    transform: `perspective(${perspective}px) translateZ(${-radius}px) rotateY(${(entering ? t : -t) * direction * angle}deg) translateZ(${radius}px) scale(${1 + (entering ? -.0165 : .011) * t})`,
    opacity: (1 - (entering ? .31 : .51) * t) * fade,
    offset: entering ? 1 - t : t,
  })
  // A wide desktop can show the far edge of a panel beyond the arc.
  // Fade that edge without changing the angle or speed of the turn.
  const frames = stage.span < stage.width ? [pose(0), pose(.76), pose(1, 0)] : [pose(0), pose(1)]
  return entering ? frames.reverse() : frames
}

// Lens adds a soft sweep from the destination tab. Keep the outer area
// translucent so the incoming face remains legible throughout its turn.
export function lensSweep(stage, rect, tabCenter) {
  const x = Math.max(0, Math.min(rect.width, tabCenter - rect.left))
  const reach = Math.hypot(Math.max(x, rect.width - x), Math.min(rect.height, stage.height))
  const feather = 14 + Math.min(125, stage.width * .205)
  const edge = 'var(--workspace-lens-radius)'
  const maskImage = `radial-gradient(circle at ${x}px 0, #000 ${edge}, rgb(0 0 0 / .76) calc(${edge} + ${feather}px))`
  const frames = [-feather, reach + feather].map(value => ({ '--workspace-lens-radius': `${value}px` }))
  return { maskImage, frames }
}
