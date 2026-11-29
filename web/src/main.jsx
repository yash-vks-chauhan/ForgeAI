import React, { useCallback, useEffect, useRef, useState } from 'react'
import { ChevronDown, CircleAlert, CircleCheck, ListChecks } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { TabsContent } from '@/components/ui/tabs'
import { Header, FileRow } from './Brand.jsx'
import { WorkspaceFrame } from './WorkspaceFrame.jsx'
import { BuildResults } from './BuildResults.jsx'
import { SourceReader } from './IndexedPreview.jsx'
import { RecoveryNotice } from './RecoveryNotice.jsx'
import { uploadRequest } from './upload.js'
import readinessArt from '../design/forgeai-readiness-documents.webp'
import { createRoot } from 'react-dom/client'
import { selectSuggestions, SUGGESTION_SLOTS } from './suggestion-selection.js'
import { AgentChat } from './AgentChat.jsx'
import { WorkspaceSidebar } from './WorkspaceSidebar.jsx'
import { agentTitle, findAgent } from './workspace-session.js'
import { useWorkspace } from './workspace-storage.js'
import { Landing, PublicSample } from './PublicSample.jsx'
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
    throw failure
  }
  return response
}

function DocumentReadiness({ report, sources = [], topics = [], actions, loadPreview, embedded = false }) {
  const {
    coverage_reviewed, usable_files, duplicate_files = [], pdf_page_issues = [], skipped_inputs = [],
  } = report || {}
  const topicGaps = report?.topic_gaps ?? topics.filter(({ status }) => status === 'unsupported')
  const issueCount = duplicate_files.length + pdf_page_issues.length + skipped_inputs.length
  return (
    <section className="source-readiness" aria-labelledby={embedded ? undefined : "readiness-heading"}>
      {!embedded && <div className="section-head results-heading">
        <div><h2 id="readiness-heading" tabIndex={-1}>Source documents</h2>
          <p>Manage the files this agent uses to answer questions.</p></div>
        {actions}
      </div>}
      {(topicGaps.length > 0 || coverage_reviewed) && <div className="workspace-coverage">
        <div>
          <span className="coverage-status">{topicGaps.length > 0 ? <CircleAlert aria-hidden="true" /> : <CircleCheck aria-hidden="true" />}
            {topicGaps.length > 0 ? 'Evidence needed' : 'Coverage reviewed'}
          </span>
          <h3>{topicGaps.length === 1 ? topicGaps[0].topic : topicGaps.length > 0 ? 'Source coverage needs review' : 'No evidence gaps flagged'}</h3>
          <p>{topicGaps.length === 1 ? topicGaps[0].evidence_requested || topicGaps[0].reason
            : topicGaps.length > 0 ? `Add evidence for ${topicGaps.length} topics in the brief.`
              : 'The coverage review found supporting evidence for the topics in this brief.'}</p>
        </div>
        {!embedded && <img src={readinessArt} width={90} height={82} alt="" />}
      </div>}
      {sources.length > 0 && <>
        <div className="workspace-document-heading"><h3>Indexed documents</h3><span>{sources.length} {sources.length === 1 ? 'file' : 'files'}</span></div>
        <ul className="document-list" aria-label="Indexed source documents">
        {sources.map((source) => {
          const { id, path, kind } = source
          return (
          <FileRow key={id || path} name={path} type={kind === 'source_policy' ? 'JSON' : undefined}>
            <span className="document-status">{kind === 'source_policy' ? 'Source catalogue' : 'Indexed'}</span>
            {id && loadPreview && <SourceReader source={source} load={loadPreview}>
              <Button type="button" size="xs" variant="ghost"
                aria-label={`Preview ${path}`}>Preview</Button>
            </SourceReader>}
          </FileRow>
          )
        })}
        </ul>
      </>}
      {Number.isInteger(usable_files) && sources.length === 0 && <p>{usable_files} {usable_files === 1 ? 'file' : 'files'} usable for indexing.</p>}
      {!report && sources.length === 0 && topicGaps.length === 0 && <p>Source details are unavailable for this run.</p>}
      {report && <details className="workspace-file-checks">
        <summary><ListChecks size={15} aria-hidden="true" /><strong>File checks</strong>
          <span>{issueCount ? `${issueCount} to review` : 'No issues'}</span><ChevronDown size={14} aria-hidden="true" /></summary>
        <dl>{[['Duplicates skipped', duplicate_files.length], ['Pages with extraction issues', pdf_page_issues.length], ['Other skipped files', skipped_inputs.length]].map(([label, count]) =>
          <div key={label}><dt>{label}</dt><dd>{count}</dd></div>)}</dl>
      {duplicate_files.length > 0 && (
        <>
          <h3>Exact duplicates</h3>
          <ul>{duplicate_files.map(({ path, matches }) => <li key={path}>{path} matches {matches}.</li>)}</ul>
        </>
      )}
      {pdf_page_issues.length > 0 && (
        <>
          <h3>PDF pages that need attention</h3>
          <ul>{pdf_page_issues.map(({ path, page, reason, action }) => (
            <li key={`${path}:${page}`}>{path}, page {page}. {reason} {action}</li>
          ))}</ul>
        </>
      )}
      {skipped_inputs.length > 0 && (
        <>
          <h3>Skipped inputs</h3>
          <ul>{skipped_inputs.map(({ path, reason, action }) => <li key={`${path}:${reason}`}>{path}. {reason} {action}</li>)}</ul>
        </>
      )}
      </details>}
      {topicGaps.length > 1 && (
        <>
          <h3>Topic coverage to review</h3>
          <p>ForgeAI could not verify supporting evidence for {topicGaps.length === 1 ? 'this topic' : 'these topics'} during the build.</p>
          {topicGaps.map(({ topic, reason, evidence_requested }) => (
            <details key={topic} className="coverage-item" open={topicGaps.length === 1 ? true : undefined}>
              <summary>{topic}</summary>
              <p>{reason}</p>
              {evidence_requested && <p>{evidence_requested}</p>}
            </details>
          ))}
        </>
      )}
      {report && !coverage_reviewed && <p>Coverage of the requested topics has yet to be reviewed.</p>}
    </section>
  )
}

const emptyDraft = { text: '', suggestion: null }
const emptyBuild = { brief: '', files: [], tournament: false }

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
  const buildSubmission = useRef(null)
  const revisionSubmission = useRef(null)
  const [accessOpen, setAccessOpen] = useState(false)
  const [showBuildFinish, setShowBuildFinish] = useState(null)
  const [updateOpen, setUpdateOpen] = useState(false)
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
  const showSources = !showChat && active?.view === 'sources' && version?.status === 'completed'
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
    if (showChat && focusNextQuestion.current && questionInput.current) {
      focusNextQuestion.current = false
      questionInput.current.focus()
    }
  }, [chat?.id, showChat])

  useEffect(() => () => questionRequest.current?.abort(), [])

  useEffect(() => {
    if (runDetail && runDetail.runId === activeId && runDetail.view === runView && job) {
      revealRunDetail(runDetail.target)
      setRunDetail(null)
    }
  }, [activeId, job, runDetail, runView])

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
      await writeSnapshot(runId, await response.blob())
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
    setUpdateOpen(false)
    setRevisionUpload(null)
    dispatch({ ...action, view })
    focusContent(focusTarget)
  }

  function openSample() {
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
    setSubmitting(true)
    setBuildUpload({ phase: 'sending', progress: null })
    setError('')
    try {
      const response = await request('/jobs', token, {
        method: 'POST', body: form, onUpload: setBuildUpload,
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
      setBuildUpload({ phase: 'failed', error: failure.message })
    } finally {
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
      setUpdateOpen(false)
      setRevisionUpload(null)
      revisionSubmission.current = null
      setShowBuildFinish(accepted.id)
      navigate({
        type: 'add-revision', runId, id: accepted.id,
        status: accepted.status, chatId: crypto.randomUUID(),
      }, 'overview')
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
          response = await request('/jobs/' + runId + '/chat', token, options)
        } catch (failure) {
          if (failure.status !== 404 || !await restoreRun(runId, token, controller.signal)) throw failure
          throw new Error('The agent reopened. Please restate your complete question with the item you meant.')
        }
      } else {
        response = await requestForRun(runId, '/chat', options)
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
      questionRequest.current = null
      setPendingQuestion(null)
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
      }
    } finally {
      setSubmitting(false)
    }
  }

  function openAuth(event, fallback) {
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

  function scrollTo(id, focusQuestion = false) {
    const section = document.getElementById(id)
    section?.scrollIntoView({ block: 'nearest' })
    if (focusQuestion) section?.querySelector('.proof-question')?.focus({ preventScroll: true })
  }

  function changeView(view) {
    if (showBuildFinish === activeId) setShowBuildFinish(null)
    dispatch({ type: 'show', view })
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

  const auth = accessOpen && googleGate ? (
    <GoogleSignIn clientId={health.google_client_id} request={apiRequest} checking={checkingSession}
      onSignIn={startOpen ? signInForBuild : onGoogleSignIn} onDismiss={dismissAuth} dark={dark} insideWorkspace={!startOpen} />
  ) : null
  const agentVisible = !sampleOpen && active && agent && authorized
  const completed = agentVisible && job?.status === 'completed'
  const versions = agentVisible ? agent.versions : undefined
  const showRun = agentVisible && job && !showChat && (job.status !== 'completed' || justFinished)
  const returnToRun = resumeRunId && (resumeRunId !== activeId || !showRun) ? () => openVersion(resumeRunId) : undefined
  const versionNumber = (versions?.findIndex(({ id }) => id === activeId) ?? -1) + 1

  function renderSidebar(close, trigger) {
    const afterClose = (callback) => (...args) => {
      close?.()
      callback(...args)
    }
    return (
      <WorkspaceSidebar agents={workspace.agents} active={sampleOpen ? null : active}
        historyLocked={historyLocked} canStartChat={canStartChat} sampleOpen={sampleOpen}
        buildOpen={!active && !sampleOpen} onSample={afterClose(openSample)}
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
    <details className="reviewer-access" open={!authorized}>
      <summary>Reviewer access</summary>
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
    </details>
  )
  const statusAlerts = (
    <>
      {sessionMessage && <p role="status" className="workspace-error">{sessionMessage}</p>}
      {error && <p role="alert" className="workspace-error">{error}</p>}
      {ready && workspaceScope && !durable && <p role="status" className="workspace-error">Browser storage is unavailable. Download the run ZIP to keep a copy of your agent.</p>}
    </>
  )

  if (startOpen) return (
    <div className="forge-app">
      <Header view="home" go={(destination) => setPage(destination === 'home' ? 'landing' : destination)}
        dark={dark} theme={changeTheme} showWorkspace={Boolean(health)}
        onRun={returnToRun} runReady={!runningId} openExample={() => scrollTo('forge-example')} openHow={() => scrollTo('forge-how')} />
      <Landing access={openBuilder} canBuild={Boolean(health)} dark={dark} openExample={() => scrollTo('forge-example', true)} />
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
                title={agent.title} isRevision={Boolean(version.parentId)}
                sourceCount={submittedBuild.current?.runId === activeId ? submittedBuild.current.inputs.files.length : undefined}
                readiness={(job.document_readiness || job.requirements?.sources?.length > 0) && (
                  <DocumentReadiness embedded report={job.document_readiness}
                    sources={job.requirements?.sources ?? job.document_readiness?.indexed_paths?.map(path => ({ path }))}
                    topics={job.requirements?.topics} loadPreview={job.status === 'completed' ? loadPreview : undefined} />
                )}>
                {job.status !== 'running' && <>
                  {needsRecovery && (canReuseInputs
                    ? <Button type="button" onClick={reuseBuildInputs}>Edit build inputs</Button>
                    : version.parentId
                      ? <Button type="button" onClick={() => openVersion(version.parentId)}>Open previous version</Button>
                      : <Button type="button" onClick={openBuilder}>Back to builder</Button>)}
                  {job.has_agent && <Button variant={needsRecovery ? 'outline' : 'default'} type="button" onClick={openTestChat}>Open test chat</Button>}
                  {job.status === 'completed' && (!needsRecovery || job.report?.partial_evaluation || job.report?.score || job.revision) &&
                    <Button type="button" variant="outline" onClick={() => changeView('overview')}>
                      {needsRecovery ? 'View partial results' : 'View build results'}
                    </Button>}
                  {job.status === 'completed' && nextAction?.target && (needsRecovery || job.revision) &&
                    <Button type="button" variant="outline" onClick={followNextAction}>{nextAction.label}</Button>}
                </>}
              </RunProgress>
            </>
          ) : ready && !googleGate && (
            <BuildForm draft={buildDraft} onDraftChange={changeBuildDraft} upload={buildUpload} onSubmit={build}
              disabled={Boolean(buildBlockedReason || submitting)} blockedReason={buildBlockedReason}
              submitting={submitting} running={Boolean(runningId)} dark={dark} />
          )}
        </div>
      </main>
      {auth}
    </div>
  )

  return (
    <div className="forge-app">
      <WorkspaceFrame title={agentVisible ? agent.title : sampleOpen ? 'Try a sample' : undefined}
        subtitle={agentVisible ? 'Document assistant' : undefined}
        onHome={() => setPage('landing')} sidebar={renderSidebar}
        view={runView} onView={changeView} views={completed && !justFinished ? { chat: version.hasAgent } : null}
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
        {sampleOpen ? <PublicSample dark={dark} /> : <>
          {reviewerAccess}
          {ready && !active && <section className="builder-page workspace-empty">
            <div className="page-title builder-title"><h2>Your workspace</h2>
              <p>{googleGate ? 'Sign in from the sidebar to build or reopen an agent.' : 'Build a new agent or choose one from the sidebar.'}</p>
            </div>
            <div className="workspace-actions">
              {!googleGate && <Button type="button" onClick={openBuilder}>Build an agent</Button>}
              <Button type="button" variant="outline" onClick={openSample}>Try a sample</Button>
            </div>
          </section>}
          {active && historyLocked && <p role="status">Use reviewer access to open the agents saved in this browser.</p>}
          {agentVisible && <>
            {saveErrors[activeId] && <p className="workspace-error" role="status">{saveErrors[activeId]}{' '}
              <Button type="button" size="sm" onClick={() => void saveRun(activeId)}>Retry save</Button>
            </p>}
            {!expired && !job && reopenNeeded !== activeId && <p role="status">Reopening the agent…</p>}
            {reopenNeeded === activeId && (
              <RecoveryNotice title="Couldn’t reopen this agent" detail="Try again to load its saved documents and results.">
                <Button type="button" size="sm" disabled={resuming} onClick={resumeHistory}>{resuming ? 'Reopening…' : 'Retry opening'}</Button>
              </RecoveryNotice>
            )}
            {completed && showSources && (
              <TabsContent value="sources" className="workspace-pane">
                <DocumentReadiness report={job.document_readiness} sources={job.requirements?.sources} topics={job.requirements?.topics}
                  loadPreview={loadPreview} actions={isCurrent && job.can_revise && (
                    <Button type="button" variant="outline" size="sm" onClick={() => { setRevisionUpload(null); setUpdateOpen(true) }} disabled={busy}>Update sources</Button>
                  )} />
                <RevisionPanel key={activeId} job={job} isCurrent={isCurrent} approved={version.approved}
                  canApprove={version.parentId === agent.currentId} saved={version.stored} busy={busy} submitting={submitting}
                  onRevise={revise} onApprove={approveRevision} dark={dark} upload={revisionUpload} open={updateOpen} onOpenChange={setUpdateOpen} />
              </TabsContent>
            )}
            {completed && runView === 'overview' && !justFinished && (
              <TabsContent value="overview" className="workspace-pane">
                <BuildResults key={activeId} job={job} onDownload={download} downloading={downloading} loadPreview={loadPreview}
                  onSources={openSources} onChat={openTestChat} onReview={followNextAction} nextAction={nextAction}
                  summary={runSummary(job, { approved: version.approved, isCurrent })} onRetryInputs={canReuseInputs ? reuseBuildInputs : undefined} />
                <RunProgress job={job} compact />
              </TabsContent>
            )}
            {(expired || (showChat && job?.has_agent && chat)) && (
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
                  onAsk={sendQuestion} onStop={() => questionRequest.current?.abort()} loadPreview={loadPreview}
                  failure={questionFailure?.chatId === chat?.id ? questionFailure : null}
                  refilling={refilling.includes(activeId)} disabled={!canStartChat || busy}
                  title={agent.title} version={versionNumber} dark={dark}
                  sourceCount={job?.requirements?.sources?.length ?? 0} onSources={openSources} />
              </TabsContent>
            )}
          </>}
        </>}
      </WorkspaceFrame>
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
