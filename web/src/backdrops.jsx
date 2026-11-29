import { useEffect, useRef, useState } from "react"
import { createApp, h, reactive } from "vue"
import GhostFibers from "./backdrops/GhostFibers.vue"
import GradientWaves from "./backdrops/GradientWaves.vue"
import DotGrid from "./backdrops/DotGrid.vue"
import Threads from "./backdrops/Threads.vue"
import "./backdrops/ghost-fibers.css"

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


export function GhostFibersBackdrop({ dark }) {
  const host = useRef(null)
  useEffect(() => {
    const preference = matchMedia("(prefers-reduced-motion: reduce)")
    let app
    function mount() {
      app?.unmount()
      const props = {
        glowColor: dark ? "#a4a4a4" : "#5e5e5e",
        lineColor: dark ? "#f7f7f7" : "#454545",
        secondaryColor: dark ? "#717171" : "#969696",
        layers: 3, twist: 1.2, threads: 72, fiberStyle: "dots",
        depthOfField: .25, glow: .33, foldGlow: .78, sparkle: .76, particles: .3, grain: .035,
        hoverEffect: "focus", intro: true, mouseInteraction: true,
        scale: 1.9, rotation: -13, speed: .32, rollSpeed: .1, pulseOnClick: false,
        brightness: dark ? 1.04 : .95, lightMode: !dark, paused: preference.matches, dpr: 1,
      }
      app = createApp({ render: () => h(GhostFibers, props) })
      app.mount(host.current)
    }
    mount()
    preference.addEventListener("change", mount)
    return () => {
      preference.removeEventListener("change", mount)
      app.unmount()
    }
  }, [dark])
  return <div className="ghost-fibers-backdrop" data-theme={dark ? "dark" : "light"} ref={host} aria-hidden="true" />
}


// The preview's Vue Bits Gradient Waves settings. Keep the canvas mounted across polls.
export function BuildBackdrop({ paused }) {
  const host = useRef(null)
  const [settings] = useState(() => reactive({
    horizonColor: "#717cb2", waveColor: "#363e6e", crestColor: "#c0c8ea", backgroundColor: "#141623",
    quality: "low", dpr: .6, speed: .26, opacity: .96, amplitude: 2.15, waveScale: .73,
    waveRatio: .82, swell: 22, turbulence: 10, relief: .88, tilt: 54, zoom: 1.71,
    sheen: .14, fogDepth: 20, grain: .07, lightAngle: 151, brightness: .98,
    intro: false, mouseInteraction: false, swellOnClick: false, paused,
  }))
  useEffect(() => {
    settings.paused = paused
  }, [paused, settings])
  useEffect(() => {
    const app = createApp({ render: () => h(GradientWaves, settings) })
    app.mount(host.current)
    return () => app.unmount()
  }, [settings])
  return <div className="build-art" ref={host} aria-hidden="true" />
}

export function LandingBackdrop({ dark }) {
  const host = useRef(null)
  useEffect(() => {
    const reduce = matchMedia('(prefers-reduced-motion: reduce)')
    let visible = true
    const settings = reactive({
      horizonColor: dark ? '#515151' : '#a4a4a4',
      waveColor: dark ? '#171717' : '#898989',
      crestColor: dark ? '#c2c2c2' : '#f9f9f9',
      backgroundColor: dark ? '#101010' : 'transparent',
      lightMode: !dark, amplitude: 2, waveScale: .82, tilt: 48, zoom: 1.36,
      quality: 'low', dpr: .75, speed: .26, sheen: .26, grain: .06,
      mouseInteraction: false, swellOnClick: false, intro: false, paused: reduce.matches,
    })
    const app = createApp({ render: () => h(GradientWaves, settings) })
    app.mount(host.current)
    const updateMotion = () => { settings.paused = !visible || document.hidden || reduce.matches }
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting
      updateMotion()
    })
    observer.observe(host.current)
    updateMotion()
    reduce.addEventListener('change', updateMotion)
    document.addEventListener('visibilitychange', updateMotion)
    return () => {
      observer.disconnect()
      reduce.removeEventListener('change', updateMotion)
      document.removeEventListener('visibilitychange', updateMotion)
      app.unmount()
    }
  }, [dark])
  return <div className="landing-waves" ref={host} aria-hidden="true" />
}
