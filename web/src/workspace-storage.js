import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { cleanWorkspace, emptyWorkspace, readWorkspace, workspaceReducer, workspaceStorageKeys, writeWorkspace } from './workspace-session.js'

function openDatabase(name) {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(name, 1)
    request.onupgradeneeded = () => {
      request.result.createObjectStore('workspace')
      request.result.createObjectStore('snapshots')
    }
    request.onsuccess = () => resolve(request.result)
    request.onerror = () => reject(request.error)
    request.onblocked = () => reject(new Error('The workspace could not be opened.'))
  })
}

function transact(database, storeNames, mode, work) {
  return new Promise((resolve, reject) => {
    const transaction = database.transaction(storeNames, mode)
    let result
    transaction.oncomplete = () => resolve(result)
    transaction.onabort = () => reject(transaction.error || new Error('Browser storage was interrupted.'))
    work(transaction, (value) => { result = value })
  })
}

function updateRecord(database, fallback, action) {
  const stores = action?.type === 'delete-agent' ? ['workspace', 'snapshots'] : 'workspace'
  return transact(database, stores, 'readwrite', (transaction, done) => {
    const store = transaction.objectStore('workspace')
    const request = store.get('agents')
    const deleted = store.get('deleted-agents')
    deleted.onsuccess = () => {
      const persisted = request.result
      const removed = new Set(deleted.result || [])
      const storedAgents = Array.isArray(persisted?.agents) ? persisted.agents : fallback.agents
      const known = new Set(storedAgents.map((agent) => agent?.id))
      const agents = action ? storedAgents : [
        ...storedAgents,
        ...fallback.agents.filter((agent) => !known.has(agent.id)),
      ]
      const workspace = cleanWorkspace({
        agents: agents.filter((agent) => !removed.has(agent?.id)),
        active: fallback.active || (action ? null : persisted?.active),
      })
      const actionApplies = action && !(action.type === 'add-agent' && removed.has(action.id))
      const updated = actionApplies ? workspaceReducer(workspace, action) : workspace
      if (action?.type === 'delete-agent' && updated !== workspace) {
        const agent = workspace.agents.find((item) => item.id === action.agentId)
        const snapshots = transaction.objectStore('snapshots')
        for (const version of agent.versions) snapshots.delete(version.id)
        // Leave a marker so legacy session migration in another tab cannot restore the agent.
        removed.add(agent.id)
        store.put([...removed], 'deleted-agents')
      }
      store.put(updated, 'agents')
      done(updated)
    }
  })
}

function readRecord(database, storeName, key) {
  return transact(database, storeName, 'readonly', (transaction, done) => {
    const request = transaction.objectStore(storeName).get(key)
    request.onsuccess = () => done(request.result)
  })
}

function sessionWorkspace(keys) {
  try {
    return readWorkspace(sessionStorage, keys)
  } catch {
    return emptyWorkspace
  }
}

function saveSession(workspace, keys) {
  try {
    return writeWorkspace(sessionStorage, workspace, keys)
  } catch {
    // In-memory chats still work if the browser blocks both storage methods.
    return false
  }
}

function clearSessionWorkspace(keys) {
  try {
    sessionStorage.removeItem(keys.session)
    if (keys.previousRun) sessionStorage.removeItem(keys.previousRun)
  } catch {
    // Some browsers disable session storage independently of IndexedDB.
  }
}

export function useWorkspace(scope = 'legacy') {
  const keys = useMemo(() => workspaceStorageKeys(scope), [scope])
  const [workspace, setWorkspace] = useState(() => sessionWorkspace(keys))
  const [ready, setReady] = useState(!keys)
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
    if (!keys) return undefined
    let cancelled = false
    async function open() {
      let connection
      try {
        connection = await openDatabase(keys.database)
        const saved = await updateRecord(connection, state.current)
        if (cancelled) {
          connection.close()
          return
        }
        database.current = connection
        replace(saved)
        clearSessionWorkspace(keys)
        setDurable(true)
        if (typeof BroadcastChannel === 'function') {
          const notifications = new BroadcastChannel(keys.database)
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
  }, [keys, replace])

  const dispatch = useCallback((action) => {
    const previous = state.current
    const next = workspaceReducer(previous, action)
    if (next === previous) return Promise.resolve(previous)
    const connection = database.current
    const approval = action.type === 'approve'
    const waitForSave = approval || ['rename-agent', 'rename-chat', 'delete-agent', 'delete-chat'].includes(action.type)
    if (!connection) {
      if (approval) return Promise.resolve(null)
      if (!saveSession(next, keys) && waitForSave) return Promise.resolve(null)
      replace(next)
      return Promise.resolve(next)
    }
    if (!waitForSave) replace(next)
    pending.current += 1
    return updateRecord(connection, previous, action).then((updated) => {
      pending.current -= 1
      if (!pending.current) replace(updated)
      channel.current?.postMessage('workspace changed')
      return updated
    }, () => {
      pending.current -= 1
      setDurable(false)
      saveSession(state.current, keys)
      return null
    })
  }, [keys, replace])

  const readSnapshot = useCallback((id) => {
    const connection = database.current
    return connection ? readRecord(connection, 'snapshots', id) : Promise.resolve(null)
  }, [])

  const writeSnapshot = useCallback((id, snapshot) => {
    const connection = database.current
    if (!connection) return Promise.reject(new Error('Browser storage is unavailable.'))
    return transact(connection, ['workspace', 'snapshots'], 'readwrite', (transaction) => {
      const request = transaction.objectStore('workspace').get('agents')
      request.onsuccess = () => {
        if (request.result?.agents?.some((agent) => agent.versions.some((version) => version.id === id))) {
          transaction.objectStore('snapshots').put(snapshot, id)
        }
      }
    })
  }, [])

  return { workspace, ready, durable, dispatch, readSnapshot, writeSnapshot }
}
