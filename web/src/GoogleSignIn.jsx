import { useEffect, useState } from 'react'
import { X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { Mark } from './Brand.jsx'
import { ThreadsBackdrop } from './backdrops.jsx'
import graphiteCheckSeal from '../design/forgeai-check-seal.svg'
import silverCheckSeal from '../design/forgeai-check-seal-dark.svg'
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

export function GoogleSignIn({ clientId, request, onSignIn, onDismiss, checking, dark, insideWorkspace }) {
  const [target, setTarget] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const [status, setStatus] = useState('loading')
  const [error, setError] = useState('')

  useEffect(() => {
    if (checking || !target) return undefined
    const controller = new AbortController()
    let signingIn = false
    let handoff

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
        if (controller.signal.aborted) return
        setStatus('complete')
        const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
        handoff = window.setTimeout(() => onSignIn(user), reduced ? 0 : 620)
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
        identity.renderButton(target, {
          theme: 'outline', size: 'large', shape: 'pill', text: 'continue_with',
          logo_alignment: 'center', width: Math.min(400, target.clientWidth || 320),
        })
        setStatus('ready')
      } catch (failure) {
        showError(failure)
      }
    }

    void renderButton()
    return () => {
      controller.abort()
      clearTimeout(handoff)
      target.replaceChildren()
    }
  }, [attempt, checking, clientId, onSignIn, request, target])

  const complete = status === 'complete'
  const signing = status === 'signing-in'
  const busy = signing || complete
  const phase = complete ? 'complete' : signing ? 'signing' : 'idle'

  return (
    <Sheet open onOpenChange={(open) => { if (!open && !busy) onDismiss() }}>
      <SheetContent side="right" className="access-sheet" data-phase={phase} showCloseButton={false}
        onCloseAutoFocus={(event) => event.preventDefault()}>
        <SheetClose asChild>
          <Button type="button" variant="ghost" size="icon-sm" className="access-close" aria-label="Close sign-in" disabled={busy}><X /></Button>
        </SheetClose>
        <div className="access-body">
          <div className="access-art" aria-hidden="true">
            <ThreadsBackdrop dark={dark} className="access-threads" build still={complete} />
            <div className="access-emblem">
              <Mark size={73} />
              {complete && <img className="access-seal" src={dark ? silverCheckSeal : graphiteCheckSeal} alt="" width={34} height={34} />}
            </div>
          </div>
          <SheetHeader className="access-heading">
            <SheetTitle>{complete ? 'You’re signed in' : signing ? 'Signing in…' : 'Sign in to ForgeAI'}</SheetTitle>
            <SheetDescription>{complete ? (insideWorkspace ? 'Returning to your workspace.' : 'Opening the agent builder.')
              : signing ? 'Getting your workspace ready.' : 'Build agents from your documents and pick up where you left off.'}</SheetDescription>
          </SheetHeader>
          <div className="access-action">
            <div ref={setTarget} className="google-identity-button" hidden={busy} />
            {busy && <div className="access-progress" aria-hidden="true"><span /></div>}
            {!busy && (checking || status === 'loading') && <p role="status">{checking ? 'Checking your session…' : 'Loading Google sign-in…'}</p>}
            {error && <p role="alert">{error}</p>}
            {status === 'failed' && <Button type="button" variant="outline" onClick={() => setAttempt((value) => value + 1)}>Try again</Button>}
          </div>
          <p className="sr-only" role="status">{complete ? 'You’re signed in.' : signing ? 'Signing in to ForgeAI.' : ''}</p>
        </div>
      </SheetContent>
    </Sheet>
  )
}
