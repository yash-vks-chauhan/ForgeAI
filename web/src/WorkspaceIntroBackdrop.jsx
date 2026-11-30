import { useEffect, useRef } from 'react'

function drawContour(canvas) {
  const { width, height } = canvas.getBoundingClientRect()
  if (!width || !height) return
  const scale = Math.min(devicePixelRatio, 2)
  canvas.width = Math.round(width * scale)
  canvas.height = Math.round(height * scale)
  const context = canvas.getContext('2d')
  context.scale(scale, scale)
  const dark = document.documentElement.classList.contains('dark')
  const compact = canvas.dataset.compact === 'true'
  const wide = width > 620
  const cx = width * (compact ? .83 : wide ? .77 : .88)
  const cy = height * (compact ? .50 : wide ? .47 : .63)
  const rx = width * (compact ? .41 : wide ? .40 : .62)
  const ry = height * (compact ? .83 : wide ? .59 : .43)
  const ink = dark ? '205,205,205' : '95,95,95'
  const shadow = dark ? '100,100,100' : '150,150,150'
  const lines = compact ? 35 : 56

  for (let i = 0; i < lines; i += 1) {
    const t = i / (lines - 1)
    const offset = (i - lines / 2) * .012
    const weight = i % 8 === 0 ? 1.5 : 1
    const gradient = context.createLinearGradient(cx - rx, cy + ry, cx + rx * .58, cy - ry)
    gradient.addColorStop(0, 'rgba(' + shadow + ',0)')
    gradient.addColorStop(.35, 'rgba(' + ink + ',' + (.08 * weight) + ')')
    gradient.addColorStop(.69, 'rgba(' + ink + ',' + ((dark ? .25 : .23) * weight) + ')')
    gradient.addColorStop(1, 'rgba(' + ink + ',' + (.095 * weight) + ')')
    context.strokeStyle = gradient
    context.lineWidth = i % 8 === 0 ? .9 : .64
    context.beginPath()
    for (let point = 0; point <= 192; point += 1) {
      const a = (point / 192) * Math.PI * 2
      const twist = .17 * Math.sin(2 * a + t * 2.3) + .08 * Math.cos(3 * a + t * 4)
      const x = cx + rx * ((1 + offset + twist) * Math.cos(a) + .17 * t) + ry * .15 * Math.sin(a)
      const y = cy + ry * (.66 + offset + twist) * Math.sin(a) - rx * .28 * Math.cos(a) + (t - .5) * ry * .79
      if (point === 0) context.moveTo(x, y)
      else context.lineTo(x, y)
    }
    context.closePath()
    context.stroke()
  }
}

export function WorkspaceIntroBackdrop({ compact = false }) {
  const ref = useRef(null)

  useEffect(() => {
    const canvas = ref.current
    const draw = () => drawContour(canvas)
    const resize = new ResizeObserver(draw)
    const theme = new MutationObserver(draw)
    resize.observe(canvas)
    theme.observe(document.documentElement, { attributes: true, attributeFilter: ['class'] })
    draw()
    return () => {
      resize.disconnect()
      theme.disconnect()
    }
  }, [])

  return <canvas ref={ref} className="fl-terrain" data-compact={compact} aria-hidden="true" />
}
