import { useEffect, useRef, useState } from 'react'
import { ArrowRight, Check, CircleAlert, LoaderCircle, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Mark } from './Brand.jsx'
import { SkeletonBlock } from './LoadingSkeleton.jsx'
import { SignInSilk } from './backdrops/SignInSilk.jsx'
import { isGoogleWorkspaceId } from './workspace-session.js'
import './sign-in.css'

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

const description = 'Build agents from your documents and return to your saved chats.'

function signInCopy(phase, slow, build) {
  switch (phase) {
    case 'waiting':
      return slow
        ? ['Still waiting for Google', 'If the Google window didn’t open, cancel and try again.']
        : ['Signing in…', 'You can finish in the Google window or return to ForgeAI.']
    case 'verifying':
      return ['Signing in…', 'Getting your workspace ready.']
    case 'failed':
      return ['Sign-in unavailable', 'You can keep exploring with a sample agent.']
    case 'cancelled':
      return ['Sign-in canceled', 'You can try again whenever you’re ready.']
    case 'complete':
      return ['You’re signed in', build ? 'You can now start building your agent.' : 'Your workspace is ready.']
    default:
      return ['Sign in to ForgeAI', description]
  }
}

export function GoogleSignIn({
  clientId, request, onSignIn, onDismiss, onSample, checking, dark, build, insideSample,
}) {
  const [target, setTarget] = useState(null)
  const [attempt, setAttempt] = useState(0)
  const [phase, setPhase] = useState('connecting')
  const [error, setError] = useState('')
  const [slow, setSlow] = useState(false)
  const [user, setUser] = useState(null)
  const title = useRef(null)
  const connect = phase === 'connecting'
  const wait = phase === 'waiting'
  const verifying = phase === 'verifying'
  const complete = phase === 'complete'
  const lock = verifying || complete
  const failed = phase === 'failed' || phase === 'cancelled'

  useEffect(() => {
    if (checking || !target || attempt === null) return undefined
    const controller = new AbortController()
    let waiting = false
    let verifyingCredential = false
    let observer
    let width = 0

    function showError(message) {
      if (controller.signal.aborted) return
      observer?.disconnect()
      target.replaceChildren()
      setError(message)
      setPhase('failed')
    }

    async function renderButton() {
      setPhase('connecting')
      setError('')
      try {
        const identity = await loadGoogleIdentity()
        if (controller.signal.aborted) return
        const response = await request('/auth/challenge', '', {
          method: 'POST', signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
        })
        const { nonce } = await response.json()
        if (controller.signal.aborted) return
        if (!nonce) throw new Error('Missing Google challenge')

        identity.initialize({
          client_id: clientId, nonce, ux_mode: 'popup',
          callback: async ({ credential, state }) => {
            if (!credential || (state && state !== nonce) || controller.signal.aborted || verifyingCredential) return
            verifyingCredential = true
            setPhase('verifying')
            try {
              const response = await request('/auth/google', '', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ credential }),
                signal: AbortSignal.any([controller.signal, AbortSignal.timeout(20000)]),
              })
              const signedIn = googleSessionUser(await response.json())
              if (!signedIn) throw new Error('Missing Google workspace')
              if (controller.signal.aborted) return
              setUser(signedIn)
              setPhase('complete')
            } catch {
              showError('We couldn’t verify your sign-in. Try again in a moment.')
            }
          },
        })

        function drawButton() {
          const measured = Math.min(400, Math.floor(target.clientWidth))
          if (controller.signal.aborted || waiting || verifyingCredential || !measured || measured === width) return
          width = measured
          target.replaceChildren()
          identity.renderButton(target, {
            theme: 'outline', size: 'large', shape: 'pill', text: 'continue_with',
            logo_alignment: 'center', width, state: nonce,
            click_listener: () => {
              if (controller.signal.aborted || waiting || verifyingCredential) return
              waiting = true
              setPhase('waiting')
            },
          })
        }
        drawButton()
        observer = new ResizeObserver(drawButton)
        observer.observe(target)
        setPhase('ready')
      } catch {
        showError('Google didn’t respond. Try again in a moment.')
      }
    }

    void renderButton()
    return () => {
      controller.abort()
      observer?.disconnect()
      target.replaceChildren()
    }
  }, [attempt, checking, clientId, request, target])

  useEffect(() => {
    setSlow(false)
    if (!connect && !wait) return undefined
    const timer = window.setTimeout(() => setSlow(true), wait ? 9000 : 3200)
    return () => window.clearTimeout(timer)
  }, [connect, wait])

  useEffect(() => {
    if (document.activeElement === document.body) title.current?.focus({ preventScroll: true })
  }, [phase])

  function cancel() {
    setAttempt(null)
    setPhase('cancelled')
  }

  function retry() {
    setPhase('connecting')
    setAttempt((previous) => (previous ?? 0) + 1)
  }

  const [heading, detail] = signInCopy(phase, slow, build)
  const busyText = verifying ? 'Opening your workspace…' : wait
    ? (slow ? 'Waiting for a response' : 'Waiting for Google…')
    : (checking ? 'Checking your session…' : slow ? 'Still connecting to Google…' : 'Connecting to Google…')

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !lock) onDismiss() }}>
      <DialogContent className="auth-review" showCloseButton={false}
        onOpenAutoFocus={(event) => { event.preventDefault(); title.current?.focus({ preventScroll: true }) }}
        onCloseAutoFocus={(event) => event.preventDefault()}>
        <div className="auth-product">
          <div className="auth-visual" aria-hidden="true">
            <SignInSilk dark={dark} still={complete} />
            <div className="auth-visual-wash" />
            <div className="auth-logo">
              <Mark size={68} />
              {complete && <span><Check size={13} strokeWidth={2.3} /></span>}
            </div>
          </div>
          <Button type="button" variant="ghost" size="icon-sm" className="auth-close" aria-label="Close sign-in"
            disabled={lock} onClick={onDismiss}><X /></Button>
          <div className="auth-copy">
            <DialogTitle ref={title} tabIndex={-1}><span key={heading} className="motion-enter">{heading}</span></DialogTitle>
            <DialogDescription><span key={detail} className="motion-enter">{detail}</span></DialogDescription>
            <div className="auth-actions">
              <div ref={setTarget} className="auth-google-target" data-visible={phase === 'ready'}
                inert={phase !== 'ready'} />
              {connect && <div className="auth-loading" role="status">
                <SkeletonBlock height="42px" radius="999px" />{busyText}
              </div>}
              {(wait || verifying) && <div className="auth-busy" role="status"><LoaderCircle size={16} aria-hidden="true" />
                <span className="motion-enter" key={busyText}>{busyText}</span>
              </div>}
              {failed && <>
                {phase === 'failed' && <p className="auth-feedback motion-enter" role="alert"><CircleAlert size={15} aria-hidden="true" />{error}</p>}
                <Button type="button" className="auth-primary" variant="outline" onClick={retry}>Try again</Button>
              </>}
              {complete && <Button type="button" className="auth-primary motion-enter" onClick={() => onSignIn(user)}>
                {build ? 'Continue to builder' : 'Continue to workspace'} <ArrowRight aria-hidden="true" />
              </Button>}
            </div>
            {wait || (connect && slow && !checking) ? (
              <Button type="button" size="sm" variant="ghost" className="auth-secondary" onClick={cancel}>Cancel sign-in</Button>
            ) : !complete && !verifying && (
              <Button type="button" size="sm" variant="ghost" className="auth-secondary" onClick={onSample}>
                {insideSample ? 'Back to sample' : 'Explore a sample'} {!insideSample && <ArrowRight aria-hidden="true" />}
              </Button>
            )}
          </div>
          <p className="sr-only" role="status">{complete ? 'You’re signed in.' : phase === 'cancelled' ? 'Sign-in canceled.' : ''}</p>
        </div>
      </DialogContent>
    </Dialog>
  )
}
