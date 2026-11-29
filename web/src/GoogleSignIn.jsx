import React, { useEffect, useRef, useState } from 'react'
import { isGoogleWorkspaceId } from './workspace-session.js'

let identityLibrary

function loadGoogleIdentity() {
  const loaded = window.google?.accounts?.id
  if (loaded) return Promise.resolve(loaded)
  if (!identityLibrary) {
    identityLibrary = new Promise((resolve, reject) => {
      const script = document.createElement('script')
      script.src = 'https://accounts.google.com/gsi/client'
      script.async = true
      function fail() {
        clearTimeout(timeout)
        script.remove()
        reject(new Error('Google sign-in could not load.'))
      }
      const timeout = setTimeout(fail, 15000)
      script.onload = () => {
        const identity = window.google?.accounts?.id
        if (!identity) return fail()
        clearTimeout(timeout)
        resolve(identity)
      }
      script.onerror = fail
      document.head.append(script)
    }).catch((failure) => {
      identityLibrary = null
      throw failure
    })
  }
  return identityLibrary
}

export function googleSessionUser(payload) {
  const user = payload?.user
  if (!isGoogleWorkspaceId(user?.workspace_id)) return null
  return { workspace_id: user.workspace_id, name: typeof user.name === 'string' ? user.name : '' }
}

export function GoogleSignIn({ clientId, request, onSignIn, onReviewerAccess, checking }) {
  const button = useRef(null)
  const [attempt, setAttempt] = useState(0)
  const [status, setStatus] = useState('loading')
  const [error, setError] = useState('')

  useEffect(() => {
    if (checking) return undefined
    const target = button.current
    const controller = new AbortController()
    let signingIn = false

    function showError(failure) {
      if (controller.signal.aborted) return
      target.replaceChildren()
      setError(failure.message)
      setStatus('failed')
    }

    async function signIn({ credential }) {
      if (controller.signal.aborted || signingIn) return
      signingIn = true
      target.replaceChildren()
      setStatus('signing-in')
      try {
        const response = await request('/auth/google', '', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ credential }),
          signal: controller.signal,
        })
        const user = googleSessionUser(await response.json())
        if (!user) throw new Error('ForgeAI could not open your Google workspace.')
        if (!controller.signal.aborted) onSignIn(user)
      } catch (failure) {
        showError(failure)
      }
    }

    async function renderButton() {
      setStatus('loading')
      setError('')
      try {
        const identity = await loadGoogleIdentity()
        if (controller.signal.aborted) return
        const response = await request('/auth/challenge', '', { method: 'POST', signal: controller.signal })
        const { nonce } = await response.json()
        if (controller.signal.aborted) return
        if (!nonce) throw new Error('ForgeAI could not start Google sign-in.')
        identity.initialize({ client_id: clientId, callback: signIn, nonce, ux_mode: 'popup' })
        identity.renderButton(target, { theme: 'outline', size: 'large', text: 'continue_with' })
        setStatus('ready')
      } catch (failure) {
        showError(failure)
      }
    }

    void renderButton()
    return () => {
      controller.abort()
      target.replaceChildren()
    }
  }, [attempt, checking, clientId, onSignIn, request])

  return (
    <section className="google-sign-in-card" aria-labelledby="google-sign-in-heading">
      <h2 id="google-sign-in-heading">Sign in to your workspace</h2>
      <p>Continue with Google to build an agent and reopen your saved runs in this browser.</p>
      <div ref={button} />
      {checking && <p role="status">Checking your session…</p>}
      {!checking && status === 'loading' && <p role="status">Loading Google sign-in…</p>}
      {!checking && status === 'signing-in' && <p role="status">Opening your workspace…</p>}
      {error && <p role="alert">{error}</p>}
      <div className="workspace-actions">
        {status === 'failed' && <button type="button" onClick={() => setAttempt((value) => value + 1)}>Try again</button>}
        {onReviewerAccess && <button type="button" className="secondary-action" onClick={onReviewerAccess}>Use a reviewer token</button>}
      </div>
    </section>
  )
}
