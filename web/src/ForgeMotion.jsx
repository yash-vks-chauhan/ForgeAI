import { useLayoutEffect, useRef, useState } from 'react'

const paths = {
  page: 'M-19 -25 H7 L20 -12 V25 H-19Z',
  forge: 'M-23 -20 L12 -27 L21 -20 L21 -13 L-9 -7 L-9 3 L12 -1 L8 9 L-9 12 L-9 25 L-23 28 Z',
  reply: 'M-25 -14 Q-25 -21 -17 -21 H17 Q25 -21 25 -14 V9 Q25 16 17 16 H-4 L-18 24 V16 Q-25 16 -25 9 Z',
  tick: 'M-26 0 L-20 -6 L-7 7 L19 -20 L26 -13 L-7 21Z',
}
const clouds = new Map()
const unit = n => Math.max(0, Math.min(n, 1))
const ease = t => t * t * (3 - 2 * t)

// Sample in row order so corresponding points stay close as one symbol forms the next.
function points(shape, context) {
  if (clouds.has(shape)) return clouds.get(shape)
  const dots = []
  const path = new Path2D(paths[shape])
  context.save()
  context.resetTransform()
  for (let y = -28; y <= 28; y += 2) {
    for (let x = -28; x <= 28; x += 2) {
      const v = shape === 'page' ? y + x * .12 : y
      if (!context.isPointInPath(path, x, v)) {
        if (shape === 'page' && x >= -25 && x < -21 && v > -21 && v < 23) dots.push([x, y, -6, .4])
        continue
      }
      if (shape === 'page') {
        if (x >= -11 && x <= (y > 10 ? 3 : 11) && [0, 7, 14].some(d => Math.abs(v - d) < 1.4)) continue
        dots.push([x, y, 0, x >= 7 && v <= -12 ? .42 : .94])
      } else if (shape === 'reply') {
        if (![-12, 0, 12].some(c => Math.hypot(x - c, y + 2) < 3.5)) dots.push([x, y, 0, .94])
      } else if (shape === 'forge') {
        dots.push([x, y, 0, x > 12 && y < -18 ? .47 : .96])
      } else {
        dots.push([x, y, 0, 1])
      }
    }
  }
  context.restore()
  clouds.set(shape, dots)
  return dots
}

function drawDot(ctx, x, y, radius, opacity) {
  ctx.globalAlpha = unit(opacity)
  ctx.beginPath()
  ctx.arc(x, y, radius, 0, 2 * Math.PI)
  ctx.fill()
}

function drawField(ctx, width, height, scale, wave, motion) {
  for (let i = -Math.floor(width / 13); i <= width / 13; i++) {
    const x = i * 6.5
    const k = x / width
    const fade = unit((Math.abs(x) - 24 * scale) / 44) * unit((.5 - Math.abs(k)) * 7)
    if (fade < .01) continue
    for (let j = -8; j <= 8; j++) {
      const t = j / 8
      const depth = 1 - Math.abs(t)
      const curl = Math.sin(15 * k + 1.7 * t + wave) * motion
      const y = (t * .26 + .1 * Math.sin(k * 11 + 2 * t) + curl * .064) * height
      drawDot(ctx, x, y, .55 + depth * .72, fade * (.045 + .21 * depth) * (.72 + .28 * Math.cos(14 * k - wave)))
    }
  }
}

function drawSymbol(ctx, from, to, elapsed, motion, dark) {
  const phase = from === to ? 1 : unit(elapsed / 650)
  const count = phase === 1 ? to.length : Math.max(to.length, from.length)
  const angle = -.09 + Math.sin(elapsed * .0024) * .075 * motion
  const cos = Math.cos(angle), sin = Math.sin(angle)
  const sweep = (elapsed % 1720) / 1720 * 98 - 49

  // A second, dimmer layer gives the silhouette its silver edge.
  for (let layer = 1; layer >= 0; layer--) {
    for (let i = 0; i < count; i++) {
      const index = Math.floor(i * to.length / count)
      const b = to[index]
      const a = from[Math.floor(i * from.length / count)] ?? [b[0] * 2.7, b[1] * .6, -3, 0]
      const t = ease(unit(phase * 1.29 - (b[1] + 28) / 210))
      if (i && t === 1 && index === Math.floor((i - 1) * to.length / count)) continue
      const lift = 4 * t * (1 - t)
      const z = a[2] + (b[2] - a[2]) * t - 8 * layer + lift * 7 * Math.sin(i * .61)
      const px = a[0] + (b[0] - a[0]) * t + lift * 6 * Math.sin(i * 1.81)
      const py = a[1] + (b[1] - a[1]) * t - lift * (4 + 5 * Math.cos(i * .57))
      const perspective = 155 / (155 + px * sin - z * cos)
      const x = (px * cos + z * sin - .39 * z) * perspective
      const y = (py - .25 * z + motion * Math.sin(elapsed * .0028 + px * .033) * 1.25) * perspective
      const flash = motion * Math.exp(-Math.pow((y + px * .34 - sweep) / 5, 2))
      const opacity = (a[3] + (b[3] - a[3]) * t) * (1 - .4 * lift)
      drawDot(ctx, x, y, (layer ? .75 : .85 + flash * .19) * perspective,
        opacity * (layer ? .29 : .93) * (1 + (dark ? .18 : -.36) * flash))
    }
  }
}

export function ForgeMotion({ shape, paused = false }) {
  const canvas = useRef(null)
  const previous = useRef([])
  const [fallback, setFallback] = useState(false)
  useLayoutEffect(() => {
    const node = canvas.current
    if (!node) return
    const ctx = node.getContext('2d')
    if (!ctx || !window.Path2D) {
      setFallback(true)
      return
    }
    const from = previous.current
    const to = points(shape, ctx)
    previous.current = to
    const reduced = matchMedia('(prefers-reduced-motion: reduce)')
    const start = performance.now()
    const duration = shape === 'tick' ? 810 : 3100
    const fade = shape === 'tick' ? 480 : 900
    let width, height, frame, last = 0

    function draw(now) {
      const elapsed = paused || reduced.matches ? duration : Math.min(duration, Math.max(0, now - start))
      if (!width || !height) return
      if (elapsed < duration) {
        frame = requestAnimationFrame(draw)
        if (last && now - last < 15) return
      }
      last = now
      const dark = document.documentElement.classList.contains('dark')
      const ink = dark ? '#f6f6f6' : '#161618'
      const scale = Math.min(2.25, height / 78, width / 123)
      const motion = 1 - ease(unit((elapsed - (duration - fade)) / fade))
      ctx.clearRect(0, 0, width, height)
      ctx.save()
      ctx.fillStyle = ink
      ctx.translate(width / 2, height * .47)
      drawField(ctx, width, height, scale, elapsed * .0017, motion)
      ctx.scale(scale, scale)
      ctx.save()
      ctx.globalAlpha = dark ? .1 : .13
      ctx.translate(0, 34)
      ctx.scale(1, .12)
      const shadow = ctx.createRadialGradient(0, 0, 0, 0, 0, 25)
      shadow.addColorStop(0, ink)
      shadow.addColorStop(1, 'transparent')
      ctx.fillStyle = shadow
      ctx.fillRect(-25, -25, 50, 50)
      ctx.restore()
      drawSymbol(ctx, from, to, elapsed, motion, dark)
      ctx.restore()
    }

    function repaint() {
      cancelAnimationFrame(frame)
      last = 0
      draw(performance.now())
    }
    function resize() {
      const ratio = Math.min(window.devicePixelRatio || 1, 2)
      width = node.clientWidth
      height = node.clientHeight
      node.width = Math.round(width * ratio)
      node.height = Math.round(height * ratio)
      ctx.setTransform(ratio, 0, 0, ratio, 0, 0)
      repaint()
    }
    const size = new ResizeObserver(resize)
    const theme = new MutationObserver(repaint)
    size.observe(node)
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
    reduced.addEventListener('change', repaint)
    resize()
    return () => {
      cancelAnimationFrame(frame)
      size.disconnect()
      theme.disconnect()
      reduced.removeEventListener('change', repaint)
    }
  }, [shape, paused])

  if (fallback) return <svg className="forge-motion" viewBox="-46 -46 92 92" aria-hidden="true">
    <path d={paths[shape]} fill="currentColor" />
  </svg>
  return <canvas ref={canvas} className="forge-motion" data-shape={shape} aria-hidden="true" />
}
