import React, { useCallback, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { selectSuggestions, SUGGESTION_SLOTS } from './suggestion-selection.js'
import { AgentChat } from './AgentChat.jsx'
import { WorkspaceSidebar } from './WorkspaceSidebar.jsx'
import { agentTitle, findAgent } from './workspace-session.js'
import { useWorkspace } from './workspace-storage.js'
import { PublicSample } from './PublicSample.jsx'
import { BuildForm } from './BuildForm.jsx'
import { RevisionPanel } from './RevisionPanel.jsx'
import { RunProgress } from './RunProgress.jsx'
import { GoogleSignIn, googleSessionUser } from './GoogleSignIn.jsx'
import { caseTarget, nextRunAction, runDetailView, runSummary } from './run-next-action.js'
import './styles.css'

const apiBase = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')

async function apiRequest(path, token, options = {}) {
  const headers = new Headers(options.headers)
  if (token.trim()) headers.set('Authorization', `Bearer ${token.trim()}`)
  const response = await fetch(`${apiBase}/api${path}`, { ...options, headers })
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const failure = new Error(typeof body?.detail === 'string' ? body.detail : `Request failed (${response.status}).`)
    failure.status = response.status
    throw failure
  }
  return response
}

function JsonDetails({ label, value }) {
  if (value == null) return null
  return (
    <details>
      <summary>{label}</summary>
      <pre>{JSON.stringify(value, null, 2)}</pre>
    </details>
  )
}

function DocumentReadiness({ report, sources = [], topics = [] }) {
  const {
    coverage_reviewed, usable_files, duplicate_files = [], pdf_page_issues = [], skipped_inputs = [],
  } = report || {}
  const topicGaps = report?.topic_gaps ?? topics.filter(({ status }) => status === 'unsupported')
  return (
    <section aria-labelledby="readiness-heading">
      <h2 id="readiness-heading" tabIndex={-1}>Document readiness</h2>
      {Number.isInteger(usable_files) && <p>{usable_files} {usable_files === 1 ? 'file' : 'files'} usable for indexing.</p>}
      {sources.length > 0 && (
        <>
          <h3>Source files</h3>
          <ul className="indexed-sources">
            {sources.map(({ id, path, kind }) => (
              <li key={id || path}><strong>{path}</strong>{kind && <span>{kind === 'source_policy' ? 'Source catalogue' : kind.toUpperCase()}</span>}</li>
            ))}
          </ul>
        </>
      )}
      {!report && sources.length === 0 && topicGaps.length === 0 && <p>Source details are unavailable for this run.</p>}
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
      {topicGaps.length > 0 && (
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

function EvaluationScore({ score, target }) {
  if (!score) return null
  const qualityKnown = typeof score.quality_pass === 'boolean'
  const unmet = []
  if (qualityKnown && !score.quality_pass) {
    if (score.total === 0) unmet.push('The evaluation has no cases.')
    if (Number.isFinite(target) && Number.isFinite(score.score) && score.score < target && score.total > 0) {
      unmet.push(`At least ${Math.ceil(target * score.total)} of ${score.total} cases must pass.`)
    }
    if (score.refusal_passed < score.refusal_total) {
      unmet.push(`Only ${score.refusal_passed} of ${score.refusal_total} refusal cases passed. All refusal cases must pass.`)
    }
    if (score.unsupported_claims > 0) {
      unmet.push(`${score.unsupported_claims} unsupported ${score.unsupported_claims === 1 ? 'claim was' : 'claims were'} recorded.`)
    }
    if (score.unscored > 0) unmet.push('Every case needs a score.')
    if (score.tool_score?.passed < score.tool_score?.total) {
      unmet.push(`Only ${score.tool_score.passed} of ${score.tool_score.total} required tool cases passed.`)
    }
  }
  return (
    <>
      <p className="score-summary">
        <span><strong>{score.passed}/{score.total} passed</strong> · {score.unscored} unscored</span>
        {qualityKnown && (
          <span className={`quality-status ${score.quality_pass ? 'quality-met' : 'quality-unmet'}`}>
            {score.quality_pass ? 'Quality target met' : 'Quality target unmet'}
          </span>
        )}
      </p>
      {unmet.length > 0 && <ul className="quality-reasons">{unmet.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
    </>
  )
}

function EvaluationDetails({ report }) {
  const score = report?.score
  const partial = report?.partial_evaluation
  const failures = report?.remaining_failures || []
  return (
    <>
      <EvaluationScore score={score} target={report?.quality_target} />
      {score?.answer_score && <p>Final answers: {score.answer_score.passed}/{score.answer_score.total} passed</p>}
      {score?.tool_score?.total > 0 && (
        <p>Tool behavior: {score.tool_score.passed}/{score.tool_score.total} passed · {score.tool_score.unscored} unscored</p>
      )}
      {partial && (
        <details open={!score}>
          <summary>Interrupted {partial.revision} evaluation</summary>
          <p>{partial.recorded}/{partial.total} cases recorded · {partial.passed} passed · {partial.failed} failed · {partial.unscored} unscored · {partial.remaining} remaining</p>
          {partial.failures.length > 0 && (
            <ul>{partial.failures.map((item) => (
              <li key={item.case_id} id={caseTarget('partial', item.case_id)} tabIndex={-1}>
                {item.question || item.case_id} — {item.reason}
              </li>
            ))}</ul>
          )}
        </details>
      )}
      {report?.error && <p role="alert">{report.error}</p>}
      {failures.length > 0 && (
        <details>
          <summary>Remaining evaluation problems ({failures.length})</summary>
          <ul>{failures.map((item) => (
            <li key={item.case_id} id={caseTarget('replay', item.case_id)} tabIndex={-1}>
              {item.question || item.case_id} — {item.reason}
              {item.response?.text && (
                <details>
                  <summary>Agent answer</summary>
                  <p>{item.response.text}</p>
                </details>
              )}
              {item.failure !== 'tool_defect' && item.tool_behavior?.checks.some((check) => !check.passed) && (
                <ul>{item.tool_behavior.checks.filter((check) => !check.passed).map((check, index) => (
                  <li key={`${check.kind}:${index}`}>{check.detail}</li>
                ))}</ul>
              )}
            </li>
          ))}</ul>
        </details>
      )}
    </>
  )
}

function Results({ job, onDownload, downloading }) {
  const effective = job.revision?.effective_score
  return (
    <section aria-labelledby="results-heading">
      <h2 id="results-heading" tabIndex={-1}>Results</h2>
      {job.revision ? (
        <>
          {effective && <p><strong>{effective.passed}/{effective.total} current checks passed</strong></p>}
          <details>
            <summary>Replay of earlier checks</summary>
            <p>These checks use the expectations from before the source update.</p>
            <EvaluationDetails report={job.report} />
          </details>
        </>
      ) : <EvaluationDetails report={job.report} />}
      {job.can_download && (
        <button type="button" onClick={onDownload} disabled={downloading}>
          {downloading ? 'Downloading…' : 'Download run ZIP'}
        </button>
      )}
      {(job.requirements || job.scorecards || job.report) && (
        <details className="run-technical-details">
          <summary>Technical details</summary>
          {job.run_status && <p>Run status {job.run_status.replaceAll('_', ' ')}</p>}
          {job.stop_reason && <p>Stop reason {job.stop_reason.replaceAll('_', ' ')}</p>}
          <JsonDetails label="Requirements" value={job.requirements} />
          <JsonDetails label="Scorecards" value={job.scorecards} />
          <JsonDetails label="Run report" value={job.report} />
        </details>
      )}
    </section>
  )
}

const emptyDraft = { text: '', suggestion: null }
const emptyBuild = { brief: '', files: [], tournament: false }

function WorkspaceStart({ onBuild, onSample }) {
  return (
    <section className="workspace-start" aria-labelledby="start-heading">
      <h2 id="start-heading">Build an agent from your documents</h2>
      <p>Describe the job and add the files it should use. ForgeAI builds a testable agent and shows the sources behind its answers.</p>
      <div className="workspace-actions">
        <button type="button" onClick={onBuild}>Build your own agent</button>
        <button type="button" className="secondary-action" onClick={onSample}>Explore an example</button>
      </div>
    </section>
  )
}

function revealRunDetail(id) {
  const target = document.getElementById(id)
  if (!target) return
  for (let parent = target.parentElement; parent; parent = parent.parentElement) {
    if (parent instanceof HTMLDetailsElement) parent.open = true
  }
  target.focus({ preventScroll: true })
  target.scrollIntoView({ block: 'nearest' })
}

function removeEntries(records, ids) {
  return Object.fromEntries(Object.entries(records).filter(([id]) => !ids.has(id)))
}

function App({
  workspaceScope, health, request, page, setPage, googleUser, googleGate, checkingSession,
  onGoogleSignIn, onReviewerAccess, onGoogleAccess, onSignOut, signingOut, sessionMessage,
}) {
  const {
    workspace, ready, durable, dispatch, readSnapshot, writeSnapshot,
  } = useWorkspace(workspaceScope)
  const [token, setToken] = useState('')
  const [verifiedToken, setVerifiedToken] = useState(null)
  const [jobs, setJobs] = useState({})
  const [drafts, setDrafts] = useState({})
  const [buildDraft, setBuildDraft] = useState(emptyBuild)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [resuming, setResuming] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [answeringChat, setAnsweringChat] = useState(null)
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
  const startOpen = page === 'initial' && ready && workspace.agents.length === 0
  const canStartChat = !sampleOpen && authorized && !expired && Boolean(job?.has_agent)
  const showChat = expired || (active?.view === 'chat' && version?.hasAgent)
  const showSources = !showChat && active?.view === 'sources' && version?.status === 'completed'
  const runView = showChat ? 'chat' : showSources ? 'sources' : 'overview'
  const busy = Boolean(runningId || answeringChat || submitting || downloading)
  const isCurrent = activeId === agent?.currentId
  const nextAction = job && runView === 'overview' ? nextRunAction(job, { isCurrent, approved: version?.approved }) : null
  const stoppedWithoutAgent = (expired && !version?.hasAgent) ||
    (job && !job.has_agent && (job.status === 'failed' || job.status === 'completed'))
  const canReuseInputs = stoppedWithoutAgent && submittedBuild.current?.runId === activeId &&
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

  useEffect(() => {
    if (runDetail && runDetail.runId === activeId && runDetail.view === runView && job) {
      revealRunDetail(runDetail.target)
      setRunDetail(null)
    }
  }, [activeId, job, runDetail, runView])

  const observe = useCallback((runId, snapshot) => {
    if (snapshot.status === 'completed' && snapshot.has_agent && submittedBuild.current?.runId === runId) {
      submittedBuild.current = null
    }
    setJobs((previous) => ({ ...previous, [runId]: snapshot }))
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
        const response = await request('/jobs/' + runningId, token, { signal: controller.signal })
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
    setSidebarOpen(false)
    setError('')
    window.requestAnimationFrame(() => target.current?.focus())
  }

  function navigate(action, view, focusTarget) {
    setPage('workspace')
    setReopenNeeded(null)
    setRunDetail(null)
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

  async function requestForRun(runId, action, init) {
    const path = '/jobs/' + runId + action
    try {
      return await request(path, token, init)
    } catch (failure) {
      if (failure.status !== 404) throw failure
      if (!await restoreRun(runId, token)) throw failure
      return await request(path, token, init)
    }
  }

  async function build(event) {
    event.preventDefault()
    if (submitting || buildBlockedReason || !buildDraft.brief.trim() || !buildDraft.files.length) return
    const form = new FormData()
    form.set('brief', buildDraft.brief)
    form.set('tournament', String(buildDraft.tournament))
    for (const file of buildDraft.files) form.append('files', file)
    setSubmitting(true)
    setError('')
    try {
      const response = await request('/jobs', token, { method: 'POST', body: form })
      const accepted = await response.json()
      submittedBuild.current = { runId: accepted.id, inputs: buildDraft }
      navigate({
        type: 'add-agent', id: accepted.id, title: agentTitle(form.get('brief')),
        status: accepted.status, chatId: crypto.randomUUID(),
      }, 'overview')
      setVerifiedToken(token.trim())
      setBuildDraft(emptyBuild)
      observe(accepted.id, accepted)
      setPollError(null)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setSubmitting(false)
    }
  }

  async function revise(event) {
    event.preventDefault()
    if (!isCurrent || busy || !job?.can_revise) return
    const runId = activeId
    const form = new FormData(event.currentTarget)
    setSubmitting(true)
    setError('')
    try {
      const response = await requestForRun(runId, '/revisions', { method: 'POST', body: form })
      const accepted = await response.json()
      navigate({
        type: 'add-revision', runId, id: accepted.id,
        status: accepted.status, chatId: crypto.randomUUID(),
      }, 'overview')
      observe(accepted.id, accepted)
      setPollError(null)
    } catch (failure) {
      if (selected.current?.runId === runId) setError(failure.message)
    } finally {
      setSubmitting(false)
    }
  }

  async function download() {
    const runId = activeId
    setDownloading(true)
    setError('')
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
    } catch (failure) {
      if (selected.current?.runId === runId) setError(failure.message)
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

  async function ask(event) {
    event.preventDefault()
    const asked = draft.text.trim()
    if (!asked || busy || !canStartChat) return
    const { runId, chatId } = active
    const clarificationId = turns.at(-1)?.answer.clarification_id
    const options = {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question: asked, clarification_id: clarificationId }),
    }
    setAnsweringChat(chatId)
    setError('')
    try {
      let response
      if (clarificationId) {
        try {
          response = await request('/jobs/' + runId + '/chat', token, options)
        } catch (failure) {
          if (failure.status !== 404 || !await restoreRun(runId, token)) throw failure
          throw new Error('The agent reopened. Please restate your complete question with the item you meant.')
        }
      } else {
        response = await requestForRun(runId, '/chat', options)
      }
      const answer = await response.json()
      const turn = { question: asked, answer, suggestedQuestion: draft.suggestion }
      dispatch({ type: 'add-turn', runId, chatId, turn })
      setDrafts((previous) => {
        const { [chatId]: _answered, ...remaining } = previous
        return remaining
      })
      if (answer.status !== 'clarify') void refillSuggestions(job, [...turns, turn])
    } catch (failure) {
      if (failure.status === 404) expire(runId)
      if (selected.current?.chatId === chatId && failure.status !== 404) setError(failure.message)
    } finally {
      setAnsweringChat(null)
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
    navigate({ type: 'build' }, 'overview')
  }

  function followNextAction() {
    if (!nextAction?.target) return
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

  return (
    <div className="workspace-shell">
      <header className="workspace-header">
        <button
          className="sidebar-toggle"
          type="button"
          aria-controls="workspace-sidebar"
          aria-expanded={sidebarOpen}
          onClick={() => setSidebarOpen((open) => !open)}
        >
          {sidebarOpen ? 'Hide chats' : 'Show chats'}
        </button>
        <h1>ForgeAI</h1>
        {!sampleOpen && !startOpen && (
          <p role="status">{health ? (health.provider === 'cloudflare' ? 'Hosted inference' : 'Local inference') : 'Connecting to the API…'}</p>
        )}
        {googleUser && (
          <div className="workspace-account">
            {googleUser.name && <span>{googleUser.name}</span>}
            <button type="button" className="secondary-action" onClick={onSignOut} disabled={signingOut}>
              {signingOut ? 'Signing out…' : 'Sign out'}
            </button>
          </div>
        )}
      </header>

      <aside id="workspace-sidebar" className={`workspace-sidebar${sidebarOpen ? ' sidebar-open' : ''}`}>
        <WorkspaceSidebar
          agents={workspace.agents}
          active={sampleOpen ? null : active}
          historyLocked={historyLocked}
          canStartChat={canStartChat}
          sampleOpen={sampleOpen}
          buildOpen={!startOpen && !active && !sampleOpen}
          onSample={openSample}
          onBuild={() => navigate({ type: 'build' }, 'overview')}
          onNewChat={() => startChat(activeId)}
          onSelectAgent={openVersion}
          onSelectChat={(runId, chatId) => navigate({ type: 'select-chat', runId, chatId }, 'chat')}
          onRename={(agentId, title) => dispatch({ type: 'rename-agent', agentId, title })}
          onAgentNewChat={startAgentChat}
          onRenameChat={(runId, chatId, title) => dispatch({ type: 'rename-chat', runId, chatId, title })}
          onDeleteChat={deleteChat}
          onDeleteAgent={deleteAgent}
          deletionDisabled={submitting}
        />
      </aside>

      <main className="workspace-main" ref={content} tabIndex={-1}>
        <div className="workspace-content">
          {sessionMessage && <p role="status" className="workspace-error">{sessionMessage}</p>}
          {startOpen ? (
            <WorkspaceStart onBuild={() => navigate({ type: 'build' }, 'overview')} onSample={openSample} />
          ) : sampleOpen ? (
            <>
              <div className="workspace-actions sample-actions">
                <button type="button" className="secondary-action" onClick={() => navigate({ type: 'build' }, 'overview')}>Build your own agent</button>
                {historyLocked && (
                  <button type="button" className="secondary-action" onClick={() => { setPage('workspace'); focusContent() }}>
                    Open saved agents
                  </button>
                )}
              </div>
              <PublicSample />
            </>
          ) : (
            <>
              {googleGate && (
                <GoogleSignIn
                  clientId={health.google_client_id}
                  request={apiRequest}
                  checking={checkingSession}
                  onSignIn={onGoogleSignIn}
                  onReviewerAccess={onReviewerAccess}
                />
              )}
              {reviewerRequired && (
                <details className="reviewer-access" open={!authorized}>
                  <summary>Reviewer access</summary>
                  <form onSubmit={resumeHistory}>
                    <label htmlFor="reviewer-token">Reviewer access token</label>
                    <div className="reviewer-controls">
                      <input id="reviewer-token" type="password" value={token} onChange={(event) => setToken(event.target.value)} autoComplete="off" />
                      {historyLocked && (
                        <button disabled={!token.trim() || resuming || submitting || !ready}>
                          {resuming ? 'Reopening…' : 'Open saved agents'}
                        </button>
                      )}
                    </div>
                    {!authorized && <small>Use your reviewer token to build or reopen saved agents on this site.</small>}
                    {onGoogleAccess && <button type="button" className="secondary-action" onClick={onGoogleAccess}>Use Google sign-in</button>}
                  </form>
                </details>
              )}
              {error && <p role="alert" className="workspace-error">{error}</p>}
              {ready && workspaceScope && !durable && <p role="status">Browser storage is unavailable. Download the run ZIP to keep a copy of your agent.</p>}
              {ready && !active && !googleGate && (
                <BuildForm
                  draft={buildDraft}
                  onDraftChange={setBuildDraft}
                  onSubmit={build}
                  disabled={Boolean(buildBlockedReason || submitting)}
                  blockedReason={buildBlockedReason}
                  submitting={submitting}
                  running={Boolean(runningId)}
                />
              )}
              {active && historyLocked && <p role="status">Enter the reviewer token to open the agents saved in this browser.</p>}
              {active && agent && authorized && (
                <>
                  <div className="agent-heading">
                    <h2>{agent.title}</h2>
                    {!expired && version.status === 'completed' && (
                      <nav className="agent-views" aria-label="Agent views">
                        {version.hasAgent && <button type="button" onClick={openTestChat} aria-current={showChat ? 'page' : undefined}>Test chat</button>}
                        <button type="button" onClick={() => dispatch({ type: 'show', view: 'sources' })} aria-current={showSources ? 'page' : undefined}>Sources</button>
                        <button type="button" onClick={() => dispatch({ type: 'show', view: 'overview' })} aria-current={runView === 'overview' ? 'page' : undefined}>Build results</button>
                      </nav>
                    )}
                  </div>
                  {agent.versions.length > 1 && (
                    <label className="version-select">Agent version
                      <select value={activeId} onChange={(event) => openVersion(event.target.value)}>
                        {agent.versions.map((entry, index) => (
                          <option key={entry.id} value={entry.id}>
                            Version {index + 1} · {entry.id === agent.currentId ? 'Current' : entry.approved ? 'Previously approved' : 'Draft'}
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  {version.stored && <p className="saved-status">Agent version saved in this browser.</p>}
                  {saveErrors[activeId] && (
                    <p className="workspace-error" role="status">{saveErrors[activeId]}{' '}
                      <button type="button" onClick={() => void saveRun(activeId)}>Retry save</button>
                    </p>
                  )}
                  {!expired && !job && reopenNeeded !== activeId && <p role="status">Reopening the agent…</p>}
                  {reopenNeeded === activeId && (
                    <button type="button" onClick={resumeHistory} disabled={resuming}>
                      {resuming ? 'Reopening…' : 'Retry opening this agent'}
                    </button>
                  )}
                  {job && !showChat && job.status !== 'completed' && (
                    <>
                      <RunProgress job={job} error={pollError?.runId === activeId ? pollError.message : null} />
                      {canReuseInputs && <button type="button" className="retry-build" onClick={reuseBuildInputs}>Edit original inputs</button>}
                      {job.document_readiness && <DocumentReadiness report={job.document_readiness} />}
                    </>
                  )}
                  {job?.status === 'completed' && showSources && (
                    <>
                      <DocumentReadiness report={job.document_readiness} sources={job.requirements?.sources} topics={job.requirements?.topics} />
                      <RevisionPanel
                        key={activeId}
                        job={job}
                        isCurrent={isCurrent}
                        approved={version.approved}
                        canApprove={version.parentId === agent.currentId}
                        saved={version.stored}
                        busy={busy}
                        submitting={submitting}
                        onRevise={revise}
                        onApprove={approveRevision}
                      />
                    </>
                  )}
                  {job?.status === 'completed' && runView === 'overview' && (
                    <>
                      <section className="run-next-action" aria-labelledby="run-summary-heading">
                        <h3 id="run-summary-heading">{runSummary(job, { approved: version.approved, isCurrent })}</h3>
                        <div className="workspace-actions">
                          {job.has_agent && <button type="button" onClick={openTestChat}>Open test chat</button>}
                          {canReuseInputs && <button type="button" onClick={reuseBuildInputs}>Edit original inputs</button>}
                          {nextAction?.target && (
                            <button type="button" className={job.has_agent || canReuseInputs ? 'secondary-action' : undefined}
                              onClick={followNextAction}>
                              {nextAction.label}
                            </button>
                          )}
                        </div>
                      </section>
                      <Results job={job} onDownload={download} downloading={downloading} />
                      <RunProgress job={job} />
                    </>
                  )}
                  {(expired || (showChat && job?.has_agent && chat)) && (
                    <>
                      {expired && canReuseInputs && <button type="button" className="retry-build" onClick={reuseBuildInputs}>Edit original inputs</button>}
                      {!expired && !version.approved && (
                        <p role="status" className="chat-draft-note">You’re testing a draft revision. Open Sources to review it.</p>
                      )}
                      <AgentChat
                        key={chat?.id}
                        turns={turns}
                        job={job}
                        expired={expired}
                        draft={draft}
                        onDraft={updateDraft}
                        questionInput={questionInput}
                        onSubmit={ask}
                        answering={answeringChat === chat?.id}
                        refilling={refilling.includes(activeId)}
                        disabled={!canStartChat || busy}
                      />
                    </>
                  )}
                </>
              )}
            </>
          )}
        </div>
      </main>
    </div>
  )
}

function ForgeAI() {
  const [health, setHealth] = useState(null)
  const [googleUser, setGoogleUser] = useState(null)
  const [sessionChecked, setSessionChecked] = useState(false)
  const [reviewerMode, setReviewerMode] = useState(false)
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

  const signIn = useCallback((user) => {
    sessionRevision.current += 1
    setReviewerMode(false)
    setPage('workspace')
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
      onReviewerAccess={health?.reviewer_token_required ? () => selectAccessMode(true) : undefined}
      onGoogleAccess={googleClientId && reviewerMode ? () => selectAccessMode(false) : undefined}
      onSignOut={signOut}
      signingOut={signingOut}
      sessionMessage={sessionMessage}
    />
  )
}

createRoot(document.getElementById('root')).render(<ForgeAI />)
