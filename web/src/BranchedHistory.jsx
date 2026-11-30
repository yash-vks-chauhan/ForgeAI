import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { createApp, h, shallowReactive } from 'vue'
import BranchedMenu from './components/BranchedMenu.vue'
import './branched-history.css'

export function BranchedHistory({ items, active, activeGroup, onSelect, actions }) {
  const container = useRef(null)
  const selected = useRef(onSelect)
  const [hosts, setHosts] = useState(() => new Map())
  const [settings] = useState(() => shallowReactive({ items, active, activeGroup }))

  useEffect(() => { selected.current = onSelect }, [onSelect])
  useEffect(() => { Object.assign(settings, { items, active, activeGroup }) }, [settings, items, active, activeGroup])

  useEffect(() => {
    let mounted = true
    const refreshHost = (key, element) => {
      if (!mounted) return
      setHosts((previous) => {
        if (previous.get(key) === (element ?? undefined)) return previous
        const next = new Map(previous)
        if (element) next.set(key, element)
        else next.delete(key)
        return next
      })
    }
    const app = createApp({
      render: () => h(BranchedMenu, {
        ...settings,
        onSelect: (value) => selected.current(value),
        onHost: refreshHost,
      }),
    })
    app.mount(container.current)
    return () => {
      mounted = false
      app.unmount()
    }
  }, [settings])

  return <div className="workspace-branch-history">
    <div ref={container} />
    {Array.from(hosts, ([key, host]) => actions.has(key) ? createPortal(actions.get(key), host, key) : null)}
  </div>
}
