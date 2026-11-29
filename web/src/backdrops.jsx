import { useEffect, useRef } from "react"
import { createApp, h, reactive } from "vue"
import Dither from "./backdrops/Dither.vue"
import DotGrid from "./backdrops/DotGrid.vue"
import Threads from "./backdrops/Threads.vue"

export function ThreadsBackdrop({ dark, className = "proof-background", build = false, still = false }) {
  const host = useRef(null)
  useEffect(() => {
    const reduce = matchMedia("(prefers-reduced-motion: reduce)")
    const settings = reactive({
      color: dark ? "#e1e1e1" : "#7a7a7a",
      opacity: build ? (dark ? .59 : .45) : (dark ? .64 : .47),
      brightness: 1.55, thickness: 1.04, softness: .8, angle: build ? -27 : 36, amplitude: 1.8,
      lineCount: 27, speed: .39, distance: build ? .62 : .55, fade: .18, paused: still || reduce.matches,
    })
    const app = createApp({ render: () => h(Threads, settings) })
    app.mount(host.current)
    const pause = () => { settings.paused = true }
    const limit = settings.paused ? 0 : setTimeout(pause, 4000)
    const onPreference = event => { if (event.matches) pause() }
    reduce.addEventListener("change", onPreference)
    return () => {
      clearTimeout(limit)
      reduce.removeEventListener("change", onPreference)
      app.unmount()
    }
  }, [build, dark, still])
  return <div className={className} ref={host} aria-hidden="true" />
}

export function DocumentBackdrop({ dark }) {
  const host = useRef(null)
  useEffect(() => {
    const reduce = matchMedia("(prefers-reduced-motion: reduce)")
    const settings = reactive({
      dotSize: 1.9, gap: 12, opacity: .65,
      baseColor: dark ? "#777777" : "#969696",
      activeColor: dark ? "#aaaaaa" : "#5f5f5f",
      proximity: 80, strength: .16, swell: .16, stretch: .08, dpr: 1,
      clickShock: false, intro: false, mouseInteraction: !reduce.matches,
    })
    const app = createApp({ render: () => h(DotGrid, settings) })
    app.mount(host.current)
    const onPreference = event => { settings.mouseInteraction = !event.matches }
    reduce.addEventListener("change", onPreference)
    return () => {
      reduce.removeEventListener("change", onPreference)
      app.unmount()
    }
  }, [dark])
  return <div className="document-backdrop" ref={host} aria-hidden="true" />
}


export function BuildBackdrop({ dark, still }) {
  const host = useRef(null)
  useEffect(() => {
    const reduce = matchMedia("(prefers-reduced-motion: reduce)")
    const settings = reactive({
      waveColor: dark ? "#8f8f8f" : "#717171",
      backgroundColor: dark ? "#111111" : "#f4f4f4",
      colorNum: 5, pixelSize: 2, waveSpeed: .11, waveFrequency: 2.4,
      waveAmplitude: .24, scale: .85, contrast: .9, brightness: .61,
      ditherMode: "bayer4", dpr: 1, intro: false, clickRipple: false,
      enableMouseInteraction: false, disableAnimation: still || reduce.matches,
    })
    const app = createApp({ render: () => h(Dither, settings) })
    app.mount(host.current)
    const pause = () => { settings.disableAnimation = true }
    const limit = settings.disableAnimation ? 0 : setTimeout(pause, 3200)
    const onPreference = event => { if (event.matches) pause() }
    reduce.addEventListener("change", onPreference)
    return () => {
      clearTimeout(limit)
      reduce.removeEventListener("change", onPreference)
      app.unmount()
    }
  }, [dark, still])
  return <div className="build-backdrop" ref={host} aria-hidden="true" />
}
