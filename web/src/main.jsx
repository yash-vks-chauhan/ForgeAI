import React, { useCallback, useEffect, useRef, useState } from 'react'
import { ArrowRight, Check, KeyRound, MessageCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { TabsContent } from '@/components/ui/tabs'
import { Header } from './Brand.jsx'
import { WorkspaceFrame } from './WorkspaceFrame.jsx'
import { WorkspaceDisclosure } from './WorkspaceDisclosure.jsx'
import { BuildResults, RunDetails } from './BuildResults.jsx'
import { DocumentReadiness } from './DocumentReadiness.jsx'
import { RecoveryNotice } from './RecoveryNotice.jsx'
import { uploadRequest } from './upload.js'
import { createRoot } from 'react-dom/client'
import { selectSuggestions, SUGGESTION_SLOTS } from './suggestion-selection.js'
import { AgentChat } from './AgentChat.jsx'
import { agentIdentity } from './agent-identity.js'
import { WorkspaceSidebar } from './WorkspaceSidebar.jsx'
import { agentTitle, findAgent } from './workspace-session.js'
import { useWorkspace } from './workspace-storage.js'
import { WorkspaceSamples } from './WorkspaceSamples.jsx'
import { WorkspaceWelcome } from './WorkspaceWelcome.jsx'
import { AgentPaneSkeleton } from './LoadingSkeleton.jsx'
import { Landing } from './Landing.jsx'
import { BuildForm } from './BuildForm.jsx'
import { RevisionPanel } from './RevisionPanel.jsx'
import { RunProgress } from './RunProgress.jsx'
import { runClockOrigin } from './run-progress.js'
import { GoogleSignIn, googleSessionUser } from './GoogleSignIn.jsx'
import { nextRunAction, runDetailView, runSummary } from './run-next-action.js'
import './styles.css'
import './app.css'
import './workspace-details.css'
import './build-progress.css'
import './workspace-intro.css'
import './workspace-controls.css'
import './mobile.css'
import './loading.css'
import './motion.css'
import './workspace-dialogs.css'
import './source-tray.css'

const apiBase = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')

async function apiRequest(path, token, options = {}) {
  const headers = new Headers(options.headers)
  if (token.trim()) headers.set('Authorization', `Bearer ${token.trim()}`)
  const url = `${apiBase}/api${path}`
  const response = options.onUpload
    ? await uploadRequest(url, { ...options, headers })
    : await fetch(url, { ...options, headers })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const failure = new Error(typeof body?.detail === 'string' ? body.detail : `Request failed (${response.status}).`)
    failure.status = response.status
    failure.retryAfter = Number(response.headers.get('Retry-After'))
    throw failure
  }
  return response
}

const emptyDraft = { text: '', suggestion: null }
const emptyBuild = { brief: '', files: [], tournament: false }

async function retryBusyChat(send, signal) {
  for (let attempt = 0; ; attempt++) {
    signal.throwIfAborted()
    try {
      return await send()
    } catch (failure) {
      if (attempt >= 3 || failure.status !== 409 || !(failure.retryAfter > 0 && failure.retryAfter <= 2)) throw failure
      await new Promise((resolve) => {
        const finish = () => {
          clearTimeout(timer)
          signal.removeEventListener('abort', finish)
          resolve()
        }
        const timer = window.setTimeout(finish, failure.retryAfter * 1000)
        signal.addEventListener('abort', finish, { once: true })
        if (signal.aborted) finish()
      })
    }
  }
}

function revealRunDetail(id) {
  const target = document.getElementById(id)
  if (!target) return
  for (let parent = target.parentElement; parent; parent = parent.parentElement) {
    if (parent instanceof HTMLDetailsElement) parent.open = true
  }
  const check = target.querySelector('[data-check-detail]')
  if (check) {
    check.focus({ preventScroll: true })
    check.click()
    return
  }
  target.focus({ preventScroll: true })
  target.scrollIntoView({ block: 'nearest' })
}

function removeEntries(records, ids) {
  return Object.fromEntries(Object.entries(records).filter(([id]) => !ids.has(id)))
}

function App({
  workspaceScope, health, request, page, setPage, googleUser, googleGate, checkingSession,
  onGoogleSignIn, onGoogleAccess, onSignOut, signingOut, sessionMessage, dark, changeTheme,
}) {
  const {
    workspace, ready, durable, dispatch, readSnapshot, writeSnapshot,
  } = useWorkspace(workspaceScope)
  const [token, setToken] = useState('')
  const [verifiedToken, setVerifiedToken] = useState(null)
  const [jobs, setJobs] = useState({})
  const [drafts, setDrafts] = useState({})
  const [buildDraft, setBuildDraft] = useState(emptyBuild)
  const [buildUpload, setBuildUpload] = useState(null)
  const [revisionUpload, setRevisionUpload] = useState(null)
  const [downloadNotice, setDownloadNotice] = useState(null)
  const buildController = useRef(null)
  const buildSubmission = useRef(null)
  const revisionSubmission = useRef(null)
  const [accessOpen, setAccessOpen] = useState(false)
  const [sampleSelection, setSampleSelection] = useState({ agent: 'paperbridge', index: 0 })
  const buildAfterAccess = useRef(false)
  const [showBuildFinish, setShowBuildFinish] = useState(null)
  const [revisionStage, setRevisionStage] = useState(null)
  const [approvedNotice, setApprovedNotice] = useState(null)
  const [technicalOpen, setTechnicalOpen] = useState(false)
  const accessTrigger = useRef(null)
  const [resuming, setResuming] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [pendingQuestion, setPendingQuestion] = useState(null)
  const [questionFailure, setQuestionFailure] = useState(null)
  const questionRequest = useRef(null)
  const answeringChat = pendingQuestion?.chatId
  const [refilling, setRefilling] = useState([])
  const [error, setError] = useState('')
  const [pollError, setPollError] = useState(null)
  const [saveErrors, setSaveErrors] = useState({})
  const [reopenNeeded, setReopenNeeded] = useState(null)
  const [runDetail, setRunDetail] = useState(null)
  const questionInput = useRef(null)
  const focusNextQuestion = useRef(false)
  const content = useRef(null)
  const active = workspace.active
  const activeId = active?.runId
  const selected = useRef(active)
  selected.current = active
  const savingRuns = useRef(new Set())
  const refillRuns = useRef(new Set())
  const initialRefills = useRef(new Set())
  const submittedBuild = useRef(null)

  const agent = findAgent(workspace, activeId)
  const version = agent?.versions.find((item) => item.id === activeId)
  const chat = agent?.chats.find((item) => item.id === active.chatId)
  const job = jobs[activeId]
  const turns = chat?.turns || []
  const draft = drafts[chat?.id] || emptyDraft
  const runningId = workspace.agents.flatMap((item) => item.versions).find((item) => item.status === 'running')?.id
  const expired = version?.status === 'expired'
  const checkSelected = Boolean(version && version.status !== 'running' && (!expired || version.stored))
  const reviewerRequired = !googleUser && !googleGate && health?.reviewer_token_required
  const authorized = Boolean(ready && health && !googleGate && (!reviewerRequired || (token.trim() && token.trim() === verifiedToken)))
  const historyLocked = workspace.agents.length > 0 && !authorized
  const sampleOpen = page === 'sample'
  const startOpen = page === 'landing' || (page === 'initial' && (!ready || workspace.agents.length === 0))
  const canStartChat = !sampleOpen && authorized && !expired && Boolean(job?.has_agent)
  const showChat = expired || (active?.view === 'chat' && version?.hasAgent)
  const replaying = revisionStage === 'replay' && job?.status === 'running' && version?.parentId
  const showSources = !showChat && active?.view === 'sources' && (version?.status === 'completed' || replaying)
  const sourceJob = replaying ? jobs[version.parentId] : job
  const runView = showChat ? 'chat' : showSources ? 'sources' : 'overview'
  const busy = Boolean(runningId || answeringChat || submitting || downloading)
  const isCurrent = activeId === agent?.currentId
  const resumeRunId = runningId ?? showBuildFinish
  const nextAction = job && runView === 'overview' ? nextRunAction(job, { isCurrent, approved: version?.approved }) : null
  const needsRecovery = expired || job?.status === 'failed' ||
    (job?.status === 'completed' && (!job.has_agent || job.report?.partial_evaluation || job.run_status === 'incomplete'))
  const justFinished = showBuildFinish === activeId && job?.status === 'completed' && runView === 'overview'
  const canReuseInputs = needsRecovery && submittedBuild.current?.runId === activeId &&
    !buildDraft.brief && !buildDraft.files.length && !buildDraft.tournament
  const buildBlockedReason = !health ? 'Connecting to ForgeAI…'
    : googleGate ? 'Sign in to build an agent.'
      : reviewerRequired && !token.trim() ? 'Enter your reviewer access token to build.'
        : runningId ? 'An agent is building. You can continue editing this draft.'
          : resuming || answeringChat || downloading ? 'Wait for the current action to finish.' : ''

  useEffect(() => {
    if (canStartChat && showChat && focusNextQuestion.current && questionInput.current) {
      focusNextQuestion.current = false
      questionInput.current.focus()
    }
  }, [answeringChat, canStartChat, chat?.id, showChat])

  useEffect(() => () => {
    questionRequest.current?.abort()
    buildController.current?.abort()
  }, [])

  useEffect(() => {
    if (!approvedNotice) return
    const timer = window.setTimeout(() => setApprovedNotice(null), 2700)
    return () => window.clearTimeout(timer)
  }, [approvedNotice])

  useEffect(() => {
    if (runDetail && runDetail.runId === activeId && runDetail.view === runView && job) {
      if (runDetail.view === 'sources' && runDetail.target !== 'readiness-heading' && job.revision && revisionStage !== 'review') {
        setRevisionStage('review')
        return
      }
      revealRunDetail(runDetail.target)
      setRunDetail(null)
    }
  }, [activeId, job, runDetail, runView, revisionStage])

  const observe = useCallback((runId, snapshot) => {
    if (snapshot.status === 'completed' && snapshot.has_agent && snapshot.run_status === 'completed' && submittedBuild.current?.runId === runId) {
      submittedBuild.current = null
    }
    const receivedAt = performance.now()
    setJobs(previous => ({
      ...previous,
      [runId]: snapshot.status === 'running'
        ? { ...snapshot, clockOrigin: runClockOrigin(previous[runId]?.clockOrigin, snapshot.elapsed_seconds, receivedAt) }
        : snapshot,
    }))
    dispatch({ type: 'status', runId, status: snapshot.status, hasAgent: snapshot.has_agent })
  }, [dispatch])

  const expire = useCallback((runId) => {
    dispatch({ type: 'status', runId, status: 'expired' })
    setJobs((previous) => {
      const { [runId]: _expired, ...remaining } = previous
      return remaining
    })
  }, [dispatch])

  const restoreRun = useCallback(async (runId, accessToken, signal) => {
    const saved = await readSnapshot(runId)
    if (!saved) return false
    const response = await request('/jobs/restore', accessToken, {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: saved,
      signal,
    })
    const restored = await response.json()
    if (restored.id !== runId) throw new Error('The saved version does not match this agent.')
    dispatch({ type: 'restored', runId })
    initialRefills.current.delete(runId)
    return true
  }, [dispatch, readSnapshot, request])

  const loadRun = useCallback(async (runId, accessToken, signal) => {
    const path = '/jobs/' + runId
    try {
      return await (await request(path, accessToken, { signal })).json()
    } catch (failure) {
      if (failure.status !== 404 || !await restoreRun(runId, accessToken, signal)) throw failure
      return await (await request(path, accessToken, { signal })).json()
    }
  }, [request, restoreRun])

  const saveRun = useCallback(async (runId) => {
    if (savingRuns.current.has(runId)) return
    savingRuns.current.add(runId)
    try {
      const response = await request('/jobs/' + runId + '/snapshot', token)
      // WebKit can reject Blob records in private IndexedDB. Both old Blob
      // records and new ArrayBuffers can be sent to restoreRun unchanged.
      await writeSnapshot(runId, await response.arrayBuffer())
      dispatch({ type: 'stored', runId })
      setSaveErrors((previous) => {
        const { [runId]: _resolved, ...remaining } = previous
        return remaining
      })
    } catch (failure) {
      setSaveErrors((previous) => ({ ...previous, [runId]: failure.message }))
    } finally {
      savingRuns.current.delete(runId)
    }
  }, [dispatch, request, token, writeSnapshot])

  useEffect(() => {
    if (!authorized || !durable) return
    for (const { versions } of workspace.agents) {
      for (const entry of versions) {
        if (entry.status === 'completed' && entry.hasAgent && jobs[entry.id]?.can_download &&
            !entry.stored && !saveErrors[entry.id]) {
          void saveRun(entry.id)
        }
      }
    }
  }, [authorized, durable, jobs, saveErrors, saveRun, workspace.agents])

  useEffect(() => {
    if (!authorized || !runningId) return undefined
    const controller = new AbortController()
    let timeout
    async function poll() {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(15_000)])
        const response = await request('/jobs/' + runningId, token, { signal })
        const next = await response.json()
        if (controller.signal.aborted) return
        if (next.status === 'completed' && selected.current?.runId === runningId && selected.current.view !== 'sources') {
          setShowBuildFinish(runningId)
        }
        observe(runningId, next)
        setPollError(null)
        if (next.status !== 'running') return
      } catch (failure) {
        if (controller.signal.aborted) return
        if (failure.status === 404) {
          expire(runningId)
          return
        }
        setPollError({ runId: runningId, message: failure.message })
      }
      timeout = window.setTimeout(poll, 1800)
    }
    poll()
    return () => { controller.abort(); window.clearTimeout(timeout) }
  }, [authorized, runningId, token, observe, expire, request])

  useEffect(() => {
    if (sampleOpen || !authorized || !activeId || !checkSelected) return undefined
    const controller = new AbortController()
    async function reopen() {
      try {
        const result = await loadRun(activeId, token, controller.signal)
        if (!controller.signal.aborted) {
          observe(activeId, result)
          setReopenNeeded(null)
        }
      } catch (failure) {
        if (controller.signal.aborted) return
        if (failure.status === 404) expire(activeId)
        else {
          setReopenNeeded(activeId)
          setError(failure.message)
        }
      }
    }
    reopen()
    return () => controller.abort()
  }, [activeId, authorized, checkSelected, expire, loadRun, observe, sampleOpen, token])

  function focusContent(target = content) {
    setError('')
    window.requestAnimationFrame(() => target.current?.focus({ preventScroll: true }))
  }

  function navigate(action, view, focusTarget) {
    setPage('workspace')
    setReopenNeeded(null)
    setRunDetail(null)
    setRevisionStage(null)
    setTechnicalOpen(false)
    setRevisionUpload(null)
    dispatch({ ...action, view })
    focusContent(focusTarget)
  }

  function openSample(agent = 'paperbridge') {
    setSampleSelection({ agent, index: 0 })
    setPage('sample')
    focusContent()
  }

  async function resumeHistory(event) {
    event.preventDefault()
    const runId = activeId || workspace.agents[0]?.currentId
    if (!runId || (reviewerRequired && !token.trim())) return
    setResuming(true)
    setError('')
    try {
      if (authorized) {
        observe(runId, await loadRun(runId, token))
      } else {
        const response = await request('/jobs/' + runId, token)
        observe(runId, await response.json())
      }
      setVerifiedToken(token.trim())
      setReopenNeeded(null)
    } catch (failure) {
      if (failure.status !== 404) {
        setError(failure.message)
        return
      }
      // The job lookup authenticates even if the in-memory run has expired.
      setVerifiedToken(token.trim())
      if (authorized) expire(runId)
    } finally {
      setResuming(false)
    }
    if (!active) navigate({ type: 'select-version', runId, chatId: crypto.randomUUID() }, 'overview')
  }

  const requestForRun = useCallback(async (runId, action, init) => {
    const path = '/jobs/' + runId + action
    try {
      return await request(path, token, init)
    } catch (failure) {
      if (failure.status !== 404) throw failure
      if (!await restoreRun(runId, token, init?.signal)) throw failure
      return await request(path, token, init)
    }
  }, [request, restoreRun, token])

  const loadPreview = useCallback(async (sourceId, signal) => {
    const response = await requestForRun(activeId, '/source-preview?source_id=' + encodeURIComponent(sourceId), { signal })
    return response.json()
  }, [activeId, requestForRun])

  function changeBuildDraft(next) {
    setBuildDraft(next)
    if (buildUpload?.phase === 'failed') setBuildUpload(null)
  }

  async function build(event) {
    event.preventDefault()
    if (submitting || buildBlockedReason || !buildDraft.brief.trim() || !buildDraft.files.length) return
    const form = new FormData()
    form.set('brief', buildDraft.brief)
    form.set('tournament', String(buildDraft.tournament))
    for (const file of buildDraft.files) form.append('files', file)
    if (buildSubmission.current?.draft !== buildDraft) {
      buildSubmission.current = { draft: buildDraft, id: crypto.randomUUID() }
    }
    const controller = new AbortController()
    buildController.current = controller
    setSubmitting(true)
    setBuildUpload({ phase: 'sending', progress: null })
    setError('')
    try {
      const response = await request('/jobs', token, {
        method: 'POST', body: form, onUpload: setBuildUpload, signal: controller.signal,
        headers: { 'X-ForgeAI-Submission': buildSubmission.current.id },
      })
      const accepted = await response.json()
      submittedBuild.current = { runId: accepted.id, inputs: buildDraft }
      setShowBuildFinish(accepted.id)
      navigate({
        type: 'add-agent', id: accepted.id, title: agentTitle(form.get('brief')),
        status: accepted.status, chatId: crypto.randomUUID(),
      }, 'overview')
      setVerifiedToken(token.trim())
      setBuildDraft(emptyBuild)
      setBuildUpload(null)
      buildSubmission.current = null
      observe(accepted.id, accepted)
      setPollError(null)
    } catch (failure) {
      setBuildUpload(controller.signal.aborted ? null : { phase: 'failed', error: failure.message })
    } finally {
      buildController.current = null
      setSubmitting(false)
    }
  }

  async function revise(files) {
    if (!isCurrent || busy || !job?.can_revise) return
    const runId = activeId
    const form = new FormData()
    for (const file of files) form.append('files', file)
    if (revisionSubmission.current?.files !== files || revisionSubmission.current?.runId !== runId) {
      revisionSubmission.current = { files, runId, id: crypto.randomUUID() }
    }
    setSubmitting(true)
    setRevisionUpload({ phase: 'sending', progress: null })
    setError('')
    try {
      const response = await requestForRun(runId, '/revisions', {
        method: 'POST', body: form, onUpload: setRevisionUpload,
        headers: { 'X-ForgeAI-Submission': revisionSubmission.current.id },
      })
      const accepted = await response.json()
      setRevisionUpload(null)
      revisionSubmission.current = null
      setShowBuildFinish(null)
      setRevisionStage('replay')
      dispatch({
        type: 'add-revision', runId, id: accepted.id, view: 'sources',
        status: accepted.status, chatId: crypto.randomUUID(),
      })
      observe(accepted.id, accepted)
      setPollError(null)
    } catch (failure) {
      if (selected.current?.runId === runId) setRevisionUpload({ phase: 'failed', error: failure.message })
    } finally {
      setSubmitting(false)
    }
  }

  async function download() {
    const runId = activeId
    setDownloading(true)
    setDownloadNotice(null)
    try {
      const response = await requestForRun(runId, '/download')
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = 'forgeai-' + runId.slice(0, 8) + '.zip'
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      setDownloadNotice({ runId, message: 'Download started. Check your browser’s downloads.' })
    } catch (failure) {
      setDownloadNotice({ runId, failed: true, message: failure.message })
    } finally {
      setDownloading(false)
    }
  }

  const refillSuggestions = useCallback(async (sourceJob, conversation) => {
    const runId = sourceJob?.id
    if (!sourceJob?.can_refill_suggestions || refillRuns.current.has(runId)) return
    const { used, unusedCount } = selectSuggestions(sourceJob.suggested_questions || [], conversation)
    if (unusedCount > SUGGESTION_SLOTS) return
    refillRuns.current.add(runId)
    setRefilling((previous) => [...previous, runId])
    try {
      const response = await request('/jobs/' + runId + '/suggestions', token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ used }),
      })
      const reserve = await response.json()
      setJobs((previous) => previous[runId]
        ? { ...previous, [runId]: { ...previous[runId], ...reserve } } : previous)
    } catch {
      // Existing verified suggestions can still be used.
    } finally {
      refillRuns.current.delete(runId)
      setRefilling((previous) => previous.filter((id) => id !== runId))
    }
  }, [request, token])

  useEffect(() => {
    if (!authorized || !showChat || !job?.has_agent || initialRefills.current.has(job.id)) return
    initialRefills.current.add(job.id)
    void refillSuggestions(job, turns)
  }, [authorized, job, showChat, turns, refillSuggestions])

  function updateDraft(next) {
    setDrafts((previous) => ({ ...previous, [chat.id]: next }))
  }

  function ask(event) {
    event.preventDefault()
    void sendQuestion(draft)
  }

  function stopQuestion() {
    const controller = questionRequest.current
    if (!controller) return
    controller.abort()
    questionRequest.current = null
    focusNextQuestion.current = true
    setPendingQuestion(null)
  }

  async function sendQuestion(input) {
    const asked = input.text.trim()
    if (!asked || busy || !canStartChat || questionRequest.current) return
    const { runId, chatId } = active
    const clarificationId = turns.at(-1)?.answer.clarification_id
    const controller = new AbortController()
    questionRequest.current = controller
    const options = {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: asked, clarification_id: clarificationId }),
      signal: controller.signal,
    }
    updateDraft(input)
    setPendingQuestion({ chatId, text: asked })
    setQuestionFailure(null)
    setError('')
    try {
      let response
      if (clarificationId) {
        try {
          response = await retryBusyChat(() => request('/jobs/' + runId + '/chat', token, options), controller.signal)
        } catch (failure) {
          if (failure.status !== 404 || !await restoreRun(runId, token, controller.signal)) throw failure
          throw new Error('The agent reopened. Please restate your complete question with the item you meant.')
        }
      } else {
        response = await retryBusyChat(() => requestForRun(runId, '/chat', options), controller.signal)
      }
      const answer = await response.json()
      if (controller.signal.aborted) return
      const turn = { question: asked, answer, suggestedQuestion: input.suggestion }
      dispatch({ type: 'add-turn', runId, chatId, turn })
      setDrafts((previous) => {
        const { [chatId]: _answered, ...remaining } = previous
        return remaining
      })
      if (answer.status !== 'clarify') void refillSuggestions(job, [...turns, turn])
    } catch (failure) {
      if (controller.signal.aborted) return
      if (failure.status === 404) expire(runId)
      else setQuestionFailure({ chatId, input, message: failure.message })
    } finally {
      if (questionRequest.current === controller) {
        questionRequest.current = null
        setPendingQuestion(null)
      }
    }
  }

  function openVersion(runId) {
    navigate({ type: 'select-version', runId, chatId: crypto.randomUUID() }, 'overview')
  }

  function startChat(runId) {
    focusNextQuestion.current = true
    navigate({ type: 'new-chat', runId, chatId: crypto.randomUUID() }, 'chat', questionInput)
  }

  function startAgentChat(agentId) {
    const savedAgent = workspace.agents.find((item) => item.id === agentId)
    const current = savedAgent?.versions.find((item) => item.id === savedAgent.currentId)
    if (current?.status !== 'completed' || !current.hasAgent) return
    startChat(current.id)
  }

  async function deleteAgent(agentId) {
    const savedAgent = workspace.agents.find((item) => item.id === agentId)
    if (!savedAgent || submitting) return null
    const updated = await dispatch({ type: 'delete-agent', agentId })
    if (!updated || updated.agents.some((item) => item.id === agentId)) return updated

    const versions = new Set(savedAgent.versions.map(({ id }) => id))
    const chats = new Set(savedAgent.chats.map(({ id }) => id))
    if (versions.has(submittedBuild.current?.runId)) submittedBuild.current = null
    if (versions.has(showBuildFinish)) setShowBuildFinish(null)
    setJobs((previous) => removeEntries(previous, versions))
    setDrafts((previous) => removeEntries(previous, chats))
    setSaveErrors((previous) => removeEntries(previous, versions))
    setReopenNeeded((previous) => versions.has(previous) ? null : previous)
    if (versions.has(activeId)) setError('')
    return updated
  }

  async function deleteChat(runId, chatId) {
    const updated = await dispatch({ type: 'delete-chat', runId, chatId, replacementChatId: crypto.randomUUID() })
    if (updated && !findAgent(updated, runId)?.chats.some((item) => item.id === chatId)) {
      setDrafts((previous) => removeEntries(previous, new Set([chatId])))
      if (active?.chatId === chatId) setError('')
    }
    return updated
  }

  function openTestChat() {
    if (showBuildFinish === activeId) setShowBuildFinish(null)
    if (showChat) {
      questionInput.current?.focus()
      return
    }
    focusNextQuestion.current = true
    dispatch({ type: 'show', view: 'chat' })
  }

  function reuseBuildInputs() {
    if (!canReuseInputs) return
    setBuildDraft(submittedBuild.current.inputs)
    setBuildUpload(null)
    if (showBuildFinish === activeId) setShowBuildFinish(null)
    navigate({ type: 'build' }, 'overview')
    setPage('builder')
  }

  function followNextAction() {
    if (!nextAction?.target) return
    if (showBuildFinish === activeId) setShowBuildFinish(null)
    const view = runDetailView(nextAction.target)
    setRunDetail({ runId: activeId, view, target: nextAction.target })
    if (view !== runView) dispatch({ type: 'show', view })
  }

  async function approveRevision() {
    const runId = activeId
    if (busy || !version?.stored || version.parentId !== agent.currentId ||
        job?.revision?.approval_eligible !== true) return
    setSubmitting(true)
    setError('')
    try {
      const saved = await dispatch({ type: 'approve', runId, eligible: true })
      if (!saved) {
        setError('Browser storage could not save your approval. The current agent is unchanged.')
      } else if (findAgent(saved, runId)?.currentId !== runId) {
        setError('The current version changed in another tab. Start your update from that version.')
      } else {
        setRevisionStage(null)
        setApprovedNotice(runId)
      }
    } finally {
      setSubmitting(false)
    }
  }

  function openAuth(event, fallback, build = false) {
    buildAfterAccess.current = build
    accessTrigger.current = fallback ?? event.currentTarget
    setAccessOpen(true)
  }

  function dismissAuth() {
    setAccessOpen(false)
    requestAnimationFrame(() => accessTrigger.current?.focus({ preventScroll: true }))
  }

  function openBuilder(event, fallback) {
    if (!health) return
    if (googleGate) {
      openAuth(event, fallback)
      return
    }
    navigate({ type: 'build' }, 'overview')
    setPage('builder')
  }

  function startFromWelcome(event) {
    if (googleGate) openAuth(event, undefined, true)
    else openBuilder(event)
  }

  function scrollTo(id) {
    document.getElementById(id)?.scrollIntoView({
      block: 'start', behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
    })
  }

  function changeView(view) {
    setRevisionStage(null)
    setTechnicalOpen(false)
    if (showBuildFinish === activeId) setShowBuildFinish(null)
    dispatch({ type: 'show', view })
  }

  function updateSources(sample = false) {
    setRevisionUpload(null)
    setRevisionStage(sample ? 'schedule' : 'edit')
  }

  const signInForBuild = useCallback((user) => onGoogleSignIn(user, true), [onGoogleSignIn])

  useEffect(() => {
    if (page !== 'build' || !ready) return
    dispatch({ type: 'build', view: 'overview' })
    setPage('builder')
  }, [dispatch, page, ready, setPage])

  function openSources() {
    changeView('sources')
    requestAnimationFrame(() => document.querySelector('.workspace-navigation [aria-selected="true"]')?.focus({ preventScroll: true }))
  }

  const accessOpensBuilder = startOpen || buildAfterAccess.current
  const auth = accessOpen && googleGate ? (
    <GoogleSignIn clientId={health.google_client_id} request={apiRequest} checking={checkingSession}
      onSignIn={accessOpensBuilder ? signInForBuild : onGoogleSignIn} onDismiss={dismissAuth}
      onSample={() => {
        if (sampleOpen) dismissAuth()
        else { setAccessOpen(false); openSample() }
      }} dark={dark} build={accessOpensBuilder} insideSample={sampleOpen} />
  ) : null
  const agentVisible = !sampleOpen && active && agent && authorized
  const completed = agentVisible && job?.status === 'completed'
  const openingAgent = agentVisible && !expired && !job && reopenNeeded !== activeId
  const sessionLoading = !ready || (googleGate && checkingSession)
  const versions = agentVisible ? agent.versions : undefined
  const versionNumber = versions ? versions.findIndex(entry => entry.id === activeId) + 1 : undefined
  const libraryExample = agentIdentity(agent?.title).title === 'Paperbridge Library'
  const showRun = agentVisible && job && !showChat && !replaying && (job.status !== 'completed' || justFinished)
  const returnToRun = resumeRunId && (resumeRunId !== activeId || !showRun) ? () => openVersion(resumeRunId) : undefined

  function openWorkspace() {
    navigate({ type: 'build' }, 'overview')
  }

  function renderSidebar(close, trigger) {
    const afterClose = (callback) => (...args) => {
      close?.()
      callback(...args)
    }
    return (
      <WorkspaceSidebar agents={workspace.agents} active={sampleOpen ? null : active}
        historyLocked={historyLocked} loading={sessionLoading} canStartChat={canStartChat} sampleOpen={sampleOpen}
        buildOpen={!active && !sampleOpen} onWorkspace={afterClose(openWorkspace)} onSample={afterClose(() => openSample())}
        onBuild={afterClose((event) => openBuilder(event, trigger?.current))} onNewChat={afterClose(() => startChat(activeId))}
        onSelectAgent={afterClose(openVersion)}
        onSelectChat={afterClose((runId, chatId) => navigate({ type: 'select-chat', runId, chatId }, 'chat'))}
        onRename={(agentId, title) => dispatch({ type: 'rename-agent', agentId, title })}
        onAgentNewChat={afterClose(startAgentChat)}
        onRenameChat={(runId, chatId, title) => dispatch({ type: 'rename-chat', runId, chatId, title })}
        onDeleteChat={deleteChat} onDeleteAgent={deleteAgent} deletionDisabled={submitting}
        onSignIn={googleGate ? afterClose((event) => openAuth(event, trigger?.current)) : undefined}
        account={googleUser} onSignOut={onSignOut} signingOut={signingOut}
        dark={dark} onThemeChange={changeTheme} />
    )
  }

  const reviewerAccess = reviewerRequired && (
    <WorkspaceDisclosure className="reviewer-access" icon={KeyRound} label="Reviewer access" open={!authorized}>
      <form onSubmit={resumeHistory}>
        <label htmlFor="reviewer-token">Reviewer access token</label>
        <div className="reviewer-controls">
          <input id="reviewer-token" type="password" value={token} onChange={(event) => setToken(event.target.value)} autoComplete="off" />
          {historyLocked && <Button disabled={!token.trim() || resuming || submitting || !ready}>
            {resuming ? 'Reopening…' : 'Open saved agents'}
          </Button>}
        </div>
        {!authorized && <small>Use your reviewer token to build or reopen saved agents on this site.</small>}
        {onGoogleAccess && <Button type="button" variant="outline" onClick={onGoogleAccess}>Use Google sign-in</Button>}
      </form>
    </WorkspaceDisclosure>
  )
  const statusAlerts = (
    <>
      {sessionMessage && <p role="status" className="workspace-error">{sessionMessage}</p>}
      {error && <p role="alert" className="workspace-error">{error}</p>}
      {ready && workspaceScope && !durable && <p role="status" className="workspace-error">Browser storage is unavailable. Download the run ZIP to keep a copy of your agent.</p>}
    </>
  )

  if (startOpen) return (
    <div className="forge-app landing-app">
      <Header view="home" go={(destination) => setPage(destination === 'home' ? 'landing' : destination)}
        dark={dark} theme={changeTheme} showWorkspace={Boolean(health)}
        onRun={returnToRun} runReady={!runningId} openExample={() => scrollTo('forge-example')} openHow={() => scrollTo('forge-how')} />
      <Landing access={openBuilder} canBuild={Boolean(health)} dark={dark} />
      {auth}
    </div>
  )

  if (page === 'builder' || showRun) return (
    <div className="forge-app">
      <Header view={showRun ? 'run' : 'builder'} dark={dark} theme={changeTheme} showWorkspace
        go={(destination) => {
          if (destination === 'home') setPage('landing')
          else {
            if (showRun && justFinished) changeView('overview')
            else if (showRun) dispatch({ type: 'build', view: 'overview' })
            setPage('workspace')
          }
        }}
        onRun={returnToRun} runReady={!runningId} />
      <main className="forge-content" ref={content} tabIndex={-1}>
        <div className={showRun ? 'build-progress-stage' : 'builder-page workspace-view-enter'}>
          {statusAlerts}
          {!showRun && reviewerAccess}
          {showRun ? (
            <>
              <RunProgress key={activeId} job={job} error={pollError?.runId === activeId ? pollError.message : null}
                title={agent.title} versionNumber={versionNumber} isRevision={Boolean(version.parentId)}
                loadPreview={loadPreview} onSources={openSources} onDownload={download} downloading={downloading}
                sourceCount={submittedBuild.current?.runId === activeId ? submittedBuild.current.inputs.files.length : undefined}
                readiness={(job.document_readiness || job.requirements?.sources?.length > 0) && (
                  <DocumentReadiness embedded title={agent.title} report={job.document_readiness}
                    sources={job.requirements?.sources ?? job.document_readiness?.indexed_paths?.map(path => ({ path }))}
                    topics={job.requirements?.topics} loadPreview={job.status === 'completed' ? loadPreview : undefined} />
                )}>
                {job.status !== 'running' && <>
                  {needsRecovery && (canReuseInputs
                    ? <Button type="button" onClick={reuseBuildInputs}>Edit build inputs</Button>
                    : version.parentId
                      ? <Button type="button" onClick={() => openVersion(version.parentId)}>Open previous version</Button>
                      : <Button type="button" onClick={openBuilder}>Back to builder</Button>)}
                  {job.has_agent && <Button variant={needsRecovery ? 'outline' : 'default'} type="button" onClick={openTestChat}><MessageCircle aria-hidden="true" />Open chat</Button>}
                  {job.status === 'completed' && (!needsRecovery || job.report?.partial_evaluation || job.report?.score || job.revision) &&
                    <Button type="button" variant="outline" onClick={() => changeView('overview')}>
                      {needsRecovery ? 'View partial results' : 'Build results'}
                    </Button>}
                  {job.status === 'completed' && nextAction?.target && (needsRecovery || job.revision) &&
                    <Button type="button" variant="outline" onClick={followNextAction}>{nextAction.label}</Button>}
                </>}
              </RunProgress>
            </>
          ) : !googleGate && (
            <BuildForm draft={buildDraft} onDraftChange={changeBuildDraft} upload={buildUpload} onSubmit={build}
              disabled={Boolean(!ready || buildBlockedReason || submitting)} blockedReason={buildBlockedReason}
              submitting={submitting} running={Boolean(runningId)} dark={dark}
              onCancelUpload={() => buildController.current?.abort()} onEdit={() => setBuildUpload(null)} />
          )}
        </div>
      </main>
      {auth}
    </div>
  )

  return (
    <div className="forge-app">
      <WorkspaceFrame title={agentVisible ? agent.title : sampleOpen ? 'Try a sample' : undefined}
        onHome={() => setPage('landing')} sidebar={renderSidebar}
        view={sampleOpen ? 'overview' : runView} onView={changeView}
        views={(completed || (openingAgent && version.status === 'completed')) && !justFinished ? { chat: version.hasAgent } : null}
        onTechnical={completed ? () => setTechnicalOpen(true) : undefined}
        onUpdateSources={showSources && isCurrent && job?.can_revise && !busy ? updateSources : undefined}
        onNewChat={canStartChat ? () => startChat(activeId) : undefined}
        onWorkspace={openWorkspace} dark={dark} onThemeChange={changeTheme}
        versions={versions} versionId={activeId} currentId={agent?.currentId} onVersion={openVersion}
        canDownload={agentVisible && job?.can_download} onDownload={download} downloading={downloading} onRun={returnToRun} runReady={!runningId} contentRef={content}>
        {statusAlerts}
        {downloadNotice && downloadNotice.runId === activeId && (
          <div className="download-notice" role={downloadNotice.failed ? 'alert' : 'status'}>
            <span>{downloadNotice.failed ? `Couldn’t download the ZIP. ${downloadNotice.message}` : downloadNotice.message}</span>
            {downloadNotice.failed && <Button type="button" size="xs" variant="outline" onClick={download}>Retry download</Button>}
            <Button type="button" size="xs" variant="ghost" onClick={() => setDownloadNotice(null)}>Dismiss</Button>
          </div>
        )}
        {sampleOpen ? (
          <WorkspaceSamples selection={sampleSelection} onSelectionChange={setSampleSelection} onBuild={startFromWelcome}
            requiresSignIn={googleGate} />
        ) : <>
          {reviewerAccess}
          {!active && <WorkspaceWelcome onSample={openSample} onBuild={startFromWelcome}
            requiresSignIn={googleGate} loading={sessionLoading} canBuild={Boolean(health)} />}
          {active && historyLocked && <p role="status">Use reviewer access to open the agents saved in this browser.</p>}
          {agentVisible && <>
            {saveErrors[activeId] && <p className="workspace-error" role="status">{saveErrors[activeId]}{' '}
              <Button type="button" size="sm" onClick={() => void saveRun(activeId)}>Retry save</Button>
            </p>}
            {openingAgent && runView !== 'chat' && <AgentPaneSkeleton view={runView} />}
            {reopenNeeded === activeId && (
              <RecoveryNotice title="Couldn’t reopen this agent" detail="Try again to load its saved documents and results.">
                <Button type="button" size="sm" disabled={resuming} onClick={resumeHistory}>{resuming ? 'Reopening…' : 'Retry opening'}</Button>
              </RecoveryNotice>
            )}
            {showSources && sourceJob && (
              <TabsContent value="sources" className="workspace-pane">
                <DocumentReadiness title={agent.title} libraryExample={libraryExample} report={sourceJob.document_readiness}
                  changes={!version.approved ? sourceJob.revision?.source_changes : undefined}
                  sources={sourceJob.requirements?.sources} topics={sourceJob.requirements?.topics}
                  loadPreview={loadPreview} updatingDisabled={busy}
                  action={job?.revision ? <Button type="button" variant={version.approved ? 'outline' : 'default'}
                    onClick={() => setRevisionStage('review')}>
                    {version.approved ? 'View changes' : 'Review draft'}<ArrowRight aria-hidden="true" />
                  </Button> : !isCurrent && !replaying && <Button type="button" variant="outline"
                    onClick={() => navigate({ type: 'select-version', runId: agent.currentId, chatId: crypto.randomUUID() }, 'sources')}>
                    View current<ArrowRight aria-hidden="true" />
                  </Button>}
                  onUpdate={isCurrent && job.can_revise ? updateSources : undefined} />
                {approvedNotice === activeId && <div className="approval-toast" role="status">
                  <Check size={15} aria-hidden="true" />Version {versionNumber} is now current
                </div>}
              </TabsContent>
            )}
            {completed && runView === 'overview' && !justFinished && (
              <TabsContent value="overview" className="workspace-pane">
                <BuildResults key={activeId} job={job} title={agent.title} versionNumber={versionNumber} onDownload={download} downloading={downloading} loadPreview={loadPreview}
                  onSources={openSources} onChat={openTestChat} onReview={followNextAction} nextAction={nextAction}
                  summary={runSummary(job, { approved: version.approved, isCurrent })} onRetryInputs={canReuseInputs ? reuseBuildInputs : undefined} />
              </TabsContent>
            )}
            {(expired || (showChat && chat && (openingAgent || job?.has_agent))) && (
              <TabsContent value="chat" className="workspace-pane">
                {expired && <RecoveryNotice title="This run expired"
                  detail={turns.length ? 'This conversation is saved. Build a new agent to ask more questions.' : 'Start a new build to run this agent again.'}>
                  <Button type="button" size="sm" onClick={canReuseInputs ? reuseBuildInputs : openBuilder}>
                    {canReuseInputs ? 'Edit original inputs' : 'Open builder'}
                  </Button>
                </RecoveryNotice>}
                {!expired && !version.approved && <p role="status" className="chat-draft-note">You’re testing a draft revision. Open Sources to review it.</p>}
                <AgentChat key={chat?.id} turns={turns} job={job} expired={expired} draft={draft} onDraft={updateDraft}
                  questionInput={questionInput} onSubmit={ask} pendingText={answeringChat === chat?.id ? pendingQuestion?.text : undefined}
                  onAsk={sendQuestion} onStop={stopQuestion} loadPreview={loadPreview}
                  failure={questionFailure?.chatId === chat?.id ? questionFailure : null}
                  refilling={refilling.includes(activeId)} disabled={!canStartChat || busy}
                  title={agent.title} dark={dark} loading={openingAgent}
                  sourceCount={job?.requirements?.sources?.length ?? 0} onSources={openSources} />
              </TabsContent>
            )}
          </>}
        </>}
      </WorkspaceFrame>
      {agentVisible && job && showSources &&
        <RevisionPanel job={job} isCurrent={isCurrent} approved={version.approved} libraryExample={libraryExample}
          canApprove={version.parentId === agent.currentId} saved={version.stored} busy={busy} submitting={submitting}
          onRevise={revise} onApprove={approveRevision} dark={dark} upload={revisionUpload}
          versionNumber={versionNumber} stage={revisionStage} onStage={setRevisionStage} onResults={() => changeView('overview')}
          loadPreview={loadPreview} error={error || saveErrors[activeId]} pollError={pollError?.runId === activeId ? pollError.message : null} />}
      {completed && <RunDetails job={job} title={agent.title} versionNumber={versionNumber}
        loadPreview={loadPreview} onSources={openSources} onDownload={download} downloading={downloading}
        open={technicalOpen} onOpenChange={setTechnicalOpen} />}
      {auth}
    </div>
  )
}

function readTheme() {
  try { return localStorage.getItem('forgeai-theme') !== 'light' } catch { return true }
}

function ForgeAI() {
  const [health, setHealth] = useState(null)
  const [googleUser, setGoogleUser] = useState(null)
  const [sessionChecked, setSessionChecked] = useState(false)
  const [reviewerMode, setReviewerMode] = useState(() => new URLSearchParams(location.search).get('access') === 'reviewer')
  const [dark, setDark] = useState(() => readTheme())

  useEffect(() => {
    document.documentElement.classList.toggle('dark', dark)
    try { localStorage.setItem('forgeai-theme', dark ? 'dark' : 'light') } catch { /* Private browsing can block local storage. */ }
  }, [dark])
  const [page, setPage] = useState('initial')
  const [signingOut, setSigningOut] = useState(false)
  const [sessionMessage, setSessionMessage] = useState('')
  const currentUser = useRef(null)
  const sessionRevision = useRef(0)
  const sessionChannel = useRef(null)
  const googleClientId = health?.google_client_id
  const account = reviewerMode ? null : googleUser

  const updateUser = useCallback((user) => {
    if (currentUser.current?.workspace_id === user?.workspace_id && currentUser.current?.name === user?.name) return
    currentUser.current = user
    setGoogleUser(user)
  }, [])

  useEffect(() => {
    let timeout
    const controller = new AbortController()
    async function connect() {
      try {
        const response = await apiRequest('/health', '', { signal: controller.signal })
        setHealth(await response.json())
      } catch {
        if (!controller.signal.aborted) timeout = window.setTimeout(connect, 4000)
      }
    }
    void connect()
    return () => { controller.abort(); window.clearTimeout(timeout) }
  }, [])

  useEffect(() => {
    if (!googleClientId) return undefined
    const controller = new AbortController()
    let latestCheck = 0

    async function checkSession() {
      const check = ++latestCheck
      const revision = sessionRevision.current
      const stillCurrent = () => !controller.signal.aborted && check === latestCheck && revision === sessionRevision.current
      try {
        const response = await apiRequest('/auth/session', '', { signal: controller.signal, cache: 'no-store' })
        const user = googleSessionUser(await response.json())
        if (stillCurrent()) updateUser(user)
      } catch {
        // A network error can be retried without discarding the current workspace.
      } finally {
        if (stillCurrent()) setSessionChecked(true)
      }
    }

    function checkOnReturn() {
      if (document.visibilityState === 'visible') void checkSession()
    }

    const channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel('forgeai-google-session') : null
    sessionChannel.current = channel
    if (channel) {
      channel.onmessage = () => {
        sessionRevision.current += 1
        updateUser(null)
        setSessionChecked(false)
        void checkSession()
      }
    }
    window.addEventListener('focus', checkOnReturn)
    document.addEventListener('visibilitychange', checkOnReturn)
    void checkSession()
    return () => {
      controller.abort()
      window.removeEventListener('focus', checkOnReturn)
      document.removeEventListener('visibilitychange', checkOnReturn)
      channel?.close()
      sessionChannel.current = null
    }
  }, [googleClientId, updateUser])

  const signIn = useCallback((user, build = false) => {
    sessionRevision.current += 1
    setReviewerMode(false)
    setPage(build ? 'build' : 'workspace')
    setSessionMessage('')
    setSessionChecked(true)
    updateUser(user)
    sessionChannel.current?.postMessage('session changed')
  }, [updateUser])

  const expireSession = useCallback((user, message) => {
    if (currentUser.current !== user) return
    sessionRevision.current += 1
    setPage(message ? 'workspace' : 'initial')
    setSessionMessage(message)
    setSessionChecked(true)
    updateUser(null)
  }, [updateUser])

  async function signOut() {
    if (!account || signingOut) return
    setSigningOut(true)
    setSessionMessage('')
    try {
      await apiRequest('/auth/logout', '', {
        method: 'POST', headers: { 'X-ForgeAI-Workspace': account.workspace_id },
      })
      expireSession(account, '')
      sessionChannel.current?.postMessage('session changed')
    } catch (failure) {
      if (failure.status === 401) expireSession(account, '')
      else if (currentUser.current === account) setSessionMessage('ForgeAI could not sign you out. Try again.')
    } finally {
      setSigningOut(false)
    }
  }

  const workspaceRequest = useCallback(async (path, token, options) => {
    if (!account) return apiRequest(path, token, options)
    const headers = new Headers(options?.headers)
    headers.set('X-ForgeAI-Workspace', account.workspace_id)
    try {
      return await apiRequest(path, '', { ...options, headers })
    } catch (failure) {
      if (failure.status === 401 && !options?.signal?.aborted) {
        expireSession(account, 'Your Google session ended. Sign in again to open your workspace.')
      }
      throw failure
    }
  }, [account, expireSession])

  function selectAccessMode(useReviewerToken) {
    setReviewerMode(useReviewerToken)
    setPage('workspace')
    setSessionMessage('')
  }

  const googleGate = Boolean(googleClientId && !account && !reviewerMode)
  const workspaceScope = account?.workspace_id ?? (health && !googleGate ? 'legacy' : null)

  return (
    <App
      key={workspaceScope ?? 'visitor'}
      workspaceScope={workspaceScope}
      health={health}
      request={workspaceRequest}
      page={page}
      setPage={setPage}
      googleUser={account}
      googleGate={googleGate}
      checkingSession={!sessionChecked}
      onGoogleSignIn={signIn}
      onGoogleAccess={googleClientId && reviewerMode ? () => selectAccessMode(false) : undefined}
      onSignOut={signOut}
      signingOut={signingOut}
      sessionMessage={sessionMessage}
      dark={dark}
      changeTheme={() => setDark((previous) => !previous)}
    />
  )
}

createRoot(document.getElementById('root')).render(<ForgeAI />)
