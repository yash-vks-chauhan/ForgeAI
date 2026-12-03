import { useEffect, useState } from 'react'

export function deferView(load) {
  let loaded
  return function DeferredView({ fallback, unavailable, ...props }) {
    const [View, setView] = useState(() => loaded)
    const [failed, setFailed] = useState(false)
    useEffect(() => {
      if (View) return undefined
      let active = true
      load().then((component) => {
        loaded = component
        if (active) setView(() => component)
      }, () => { if (active) setFailed(true) })
      return () => { active = false }
    }, [View])
    if (View) return <View {...props} />
    return failed ? unavailable : fallback
  }
}
