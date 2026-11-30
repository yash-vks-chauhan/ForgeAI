import { useEffect, useRef } from 'react'
import { createApp, h, reactive } from 'vue'
import Silk from './Silk.vue'

export function SignInSilk({ dark, still }) {
  const host = useRef(null)
  const isStill = useRef(still)
  const syncMotion = useRef(null)

  useEffect(() => {
    isStill.current = still
    syncMotion.current?.()
  }, [still])

  useEffect(() => {
    const reduce = matchMedia('(prefers-reduced-motion: reduce)')
    const settings = reactive({
      speed: .55, scale: .82, rotation: 23, color: dark ? '#6e6e6e' : '#a1a1a1',
      sheenColor: dark ? '#eeeeee' : '#f4f4f4', sheen: .68, depth: .58, glow: .21,
      ripple: .62, wave: .82, noiseIntensity: .25, mouseInteraction: false, clickRipple: false,
      intro: false, lightMode: !dark, dpr: 1, paused: false,
    })
    let finished = false
    function sync() {
      settings.paused = isStill.current || finished || document.hidden || reduce.matches
    }
    syncMotion.current = sync
    sync()
    const app = createApp({ render: () => h(Silk, settings) })
    app.mount(host.current)
    const limit = window.setTimeout(() => {
      finished = true
      sync()
    }, 6500)
    reduce.addEventListener('change', sync)
    document.addEventListener('visibilitychange', sync)
    return () => {
      syncMotion.current = null
      window.clearTimeout(limit)
      reduce.removeEventListener('change', sync)
      document.removeEventListener('visibilitychange', sync)
      app.unmount()
    }
  }, [dark])

  return <div className="auth-shader" ref={host} aria-hidden="true" />
}
