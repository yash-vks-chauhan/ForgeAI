import { useCallback, useEffect, useRef, useState } from 'react'
import { cleanWorkspace, emptyWorkspace, readWorkspace, workspaceReducer, writeWorkspace } from './workspace-session.js'

function openDatabase() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('forgeai-workspace', 1)
    request.onupgradeneeded = () => {
      request.result.createObjectStore('workspace')
      request.result.createObjectStore('snapshots')
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
    request.onblocked = () => reject(new Error('The workspace could not be opened.'))
  })
}

function transact(database, storeName, mode, work) {
  return new Promise((resolve, reject) => {
    const transaction = database.transaction(storeName, mode)
    let result
    transaction.oncomplete = () => resolve(result)
    transaction.onabort = () => reject(transaction.error || new Error('Browser storage was interrupted.'))
    work(transaction.objectStore(storeName), (value) => { result = value })
  })
}

function updateRecord(database, fallback, action) {
  return transact(database, 'workspace', 'readwrite', (store, done) => {
    const request = store.get('agents')
    request.onsuccess = () => {
      const persisted = request.result
      const known = new Set(persisted?.agents.map((agent) => agent.id))
      const workspace = persisted ? cleanWorkspace({
        agents: action ? persisted.agents : [
          ...persisted.agents,
          ...fallback.agents.filter((agent) => !known.has(agent.id)),
        ],
        active: fallback.active || (action ? null : persisted.active),
      }) : fallback
      const updated = action ? workspaceReducer(workspace, action) : workspace
      store.put(updated, 'agents')
      done(updated)
    }
  })
}

function readRecord(database, storeName, key) {
  return transact(database, storeName, 'readonly', (store, done) => {
    const request = store.get(key)
    request.onsuccess = () => done(request.result)
  })
}

function legacyWorkspace() {
  try {
    return readWorkspace(sessionStorage)
  } catch {
    return emptyWorkspace
  }
}

function saveSession(workspace) {
  try {
    return writeWorkspace(sessionStorage, workspace)
  } catch {
    // In-memory chats still work if the browser blocks both storage methods.
    return false
  }
}

function clearLegacyWorkspace() {
  try {
    sessionStorage.removeItem('forgeai.workspace.v1')
    sessionStorage.removeItem('forgeai.activeRun')
  } catch {
    // Some browsers disable session storage independently of IndexedDB.
  }
}

export function useWorkspace() {
  const [workspace, setWorkspace] = useState(legacyWorkspace)
  const [ready, setReady] = useState(false)
  const [durable, setDurable] = useState(false)
  const state = useRef(workspace)
  const database = useRef(null)
  const channel = useRef(null)
  const pending = useRef(0)

  const replace = useCallback((next) => {
    state.current = next
    setWorkspace(next)
  }, [])

  useEffect(() => {
    let cancelled = false
    async function open() {
      let connection
      try {
        connection = await openDatabase()
        const saved = await updateRecord(connection, state.current)
        if (cancelled) {
          connection.close()
          return
        }
        database.current = connection
        replace(saved)
        clearLegacyWorkspace()
        setDurable(true)
        if (typeof BroadcastChannel === 'function') {
          const notifications = new BroadcastChannel('forgeai-workspace')
          channel.current = notifications
          notifications.onmessage = async () => {
            if (pending.current) return
            try {
              const latest = await readRecord(connection, 'workspace', 'agents')
              if (latest && !cancelled && !pending.current) {
                replace(cleanWorkspace({ ...latest, active: state.current.active }))
              }
            } catch {
              // This tab still has its last workspace state.
            }
          }
        }
      } catch {
        connection?.close()
        if (!cancelled) setDurable(false)
      } finally {
        if (!cancelled) setReady(true)
      }
    }
    void open()
    return () => {
      cancelled = true
      channel.current?.close()
      channel.current = null
      database.current?.close()
      database.current = null
    }
  }, [replace])

  const dispatch = useCallback((action) => {
    const previous = state.current
    const next = workspaceReducer(previous, action)
    if (next === previous) return Promise.resolve(previous)
    const connection = database.current
    const approval = action.type === 'approve'
    const rename = action.type === 'rename-agent'
    if (!connection) {
      if (approval || (rename && !saveSession(next))) return Promise.resolve(null)
      if (!rename) saveSession(next)
      replace(next)
      return Promise.resolve(next)
    }
    if (!approval && !rename) replace(next)
    pending.current += 1
    return updateRecord(connection, previous, action).then((updated) => {
      pending.current -= 1
      if (!pending.current) replace(updated)
      channel.current?.postMessage('workspace changed')
      return updated
    }, () => {
      pending.current -= 1
      setDurable(false)
      saveSession(state.current)
      return null
    })
  }, [replace])

  const readSnapshot = useCallback((id) => {
    const connection = database.current
    return connection ? readRecord(connection, 'snapshots', id) : Promise.resolve(null)
  }, [])

  const writeSnapshot = useCallback((id, snapshot) => {
    const connection = database.current
    if (!connection) return Promise.reject(new Error('Browser storage is unavailable.'))
    return transact(connection, 'snapshots', 'readwrite', (store) => { store.put(snapshot, id) })
  }, [])

  return { workspace, ready, durable, dispatch, readSnapshot, writeSnapshot }
}
