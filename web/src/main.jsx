import React, { useCallback, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { selectSuggestions, SUGGESTION_SLOTS } from './suggestion-selection.js'
import { AgentChat } from './AgentChat.jsx'
import { WorkspaceSidebar } from './WorkspaceSidebar.jsx'
import { agentTitle, findAgent } from './workspace-session.js'
import { useWorkspace } from './workspace-storage.js'
import { PublicSample } from './PublicSample.jsx'
import { RevisionPanel } from './RevisionPanel.jsx'
import { caseTarget, nextRunAction } from './run-next-action.js'
import './styles.css'

const apiBase = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')

async function request(path, token, options = {}) {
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

function DocumentReadiness({ report }) {
  if (!report) return null
  const { coverage_reviewed, usable_files, duplicate_files, pdf_page_issues, skipped_inputs, topic_gaps } = report
  return (
    <section aria-labelledby="readiness-heading">
      <h2 id="readiness-heading" tabIndex={-1}>Document readiness</h2>
      <p>{usable_files} {usable_files === 1 ? 'file' : 'files'} usable for indexing.</p>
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
      {topic_gaps.length > 0 && (
        <>
          <h3>Evidence to supply</h3>
          <ul>{topic_gaps.map(({ topic, reason, evidence_requested }) => (
            <li key={topic}><strong>{topic}</strong>. {reason} {evidence_requested}</li>
          ))}</ul>
        </>
      )}
      {!coverage_reviewed && <p>Coverage of the requested topics has yet to be reviewed.</p>}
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

function Results({ job, onDownload, downloading }) {
  if (job.status !== 'completed') return null
  const unsupported = !job.document_readiness
    ? job.requirements?.topics?.filter((topic) => topic.status === 'unsupported') || []
    : []
  const score = job.report?.score
  const partial = job.report?.partial_evaluation
  const failures = job.report?.remaining_failures || []
  return (
    <section aria-labelledby="results-heading">
      <h2 id="results-heading" tabIndex={-1}>Results</h2>
      {job.run_status && <p>Status: {job.run_status.replaceAll('_', ' ')}</p>}
      {job.stop_reason && <p>{job.stop_reason.replaceAll('_', ' ')}</p>}
      <EvaluationScore score={score} target={job.report?.quality_target} />
      {score?.answer_score && <p>Final answers: {score.answer_score.passed}/{score.answer_score.total} passed</p>}
      {score?.tool_score?.total > 0 && (
        <p>Tool behavior: {score.tool_score.passed}/{score.tool_score.total} passed · {score.tool_score.unscored} unscored</p>
      )}
      {job.can_download && (
        <button type="button" onClick={onDownload} disabled={downloading}>
          {downloading ? 'Downloading…' : 'Download run ZIP'}
        </button>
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
      {job.report?.error && <p role="alert">{job.report.error}</p>}
      {unsupported.length > 0 && (
        <>
          <h3>Unsupported topics</h3>
          <ul>{unsupported.map((topic) => <li key={topic.topic}>{topic.topic} — {topic.reason}</li>)}</ul>
        </>
      )}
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
      <JsonDetails label="Requirements" value={job.requirements} />
      <JsonDetails label="Scorecards" value={job.scorecards} />
      <JsonDetails label="Run report" value={job.report} />
    </section>
  )
}

const emptyDraft = { text: '', suggestion: null }

function BuildForm({ onSubmit, disabled, submitting, running }) {
  return (
    <section className="build-panel" aria-labelledby="build-heading">
      <h2 id="build-heading">Build an agent</h2>
      <form onSubmit={onSubmit}>
        <label htmlFor="brief">Brief</label>
        <textarea
          id="brief" name="brief" rows="5" maxLength="4000" required
          placeholder="Who will use this agent and what should it help them do?"
        />
        <label htmlFor="documents">Source documents</label>
        <input id="documents" name="files" type="file" accept=".pdf,.txt,.md,.csv,.json" multiple required aria-describedby="upload-limits" />
        <small id="upload-limits">PDF, TXT, MD or CSV. Add forgeai-sources.json for governed catalogues. Up to 12 files, 5 MB each and 12 MB total.</small>
        <details>
          <summary>Advanced build options</summary>
          <label className="checkbox">
            <input type="checkbox" name="tournament" /> Compare two candidate prompts
          </label>
        </details>
        <button disabled={disabled}>{submitting ? 'Uploading…' : running ? 'Building…' : 'Build agent'}</button>
      </form>
    </section>
  )
}

function RunProgress({ job, error }) {
  return (
    <section aria-labelledby="progress-heading">
      <h2 id="progress-heading">Run progress</h2>
      <p role="status">{job.error || error || (job.status === 'running' ? 'Running' : job.status === 'failed' ? 'Failed' : 'Finished')}</p>
      {job.events?.length > 0 && (
        <>
          <p>{job.events.at(-1)}</p>
          <details>
            <summary>Full progress log</summary>
            <ol>{job.events.map((entry, index) => <li key={index}>{entry}</li>)}</ol>
          </details>
        </>
      )}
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

function App() {
  const {
    workspace, ready, durable, dispatch, readSnapshot, writeSnapshot,
  } = useWorkspace()
  const [page, setPage] = useState('initial')
  const [health, setHealth] = useState(null)
  const [token, setToken] = useState('')
  const [verifiedToken, setVerifiedToken] = useState(null)
  const [jobs, setJobs] = useState({})
  const [drafts, setDrafts] = useState({})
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

  const agent = findAgent(workspace, activeId)
  const version = agent?.versions.find((item) => item.id === activeId)
  const chat = agent?.chats.find((item) => item.id === active.chatId)
  const job = jobs[activeId]
  const turns = chat?.turns || []
  const draft = drafts[chat?.id] || emptyDraft
  const runningId = workspace.agents.flatMap((item) => item.versions).find((item) => item.status === 'running')?.id
  const expired = version?.status === 'expired'
  const checkSelected = Boolean(version && version.status !== 'running' && (!expired || version.stored))
  const reviewerRequired = health?.reviewer_token_required
  const authorized = Boolean(ready && health && (!reviewerRequired || (token.trim() && token.trim() === verifiedToken)))
  const historyLocked = workspace.agents.length > 0 && !authorized
  const sampleOpen = page === 'sample' || (page === 'initial' && ready && workspace.agents.length === 0)
  const canStartChat = !sampleOpen && authorized && !expired && Boolean(job?.has_agent)
  const showChat = expired || (active?.view === 'chat' && version?.hasAgent)
  const busy = Boolean(runningId || answeringChat || submitting || downloading)
  const isCurrent = activeId === agent?.currentId
  const nextAction = job && !showChat ? nextRunAction(job, { isCurrent, approved: version?.approved }) : null

  useEffect(() => {
    if (showChat && focusNextQuestion.current && questionInput.current) {
      focusNextQuestion.current = false
      questionInput.current.focus()
    }
  }, [chat?.id, showChat])

  useEffect(() => {
    let timeout
    const controller = new AbortController()
    async function connect() {
      try {
        const response = await request('/health', '', { signal: controller.signal })
        setHealth(await response.json())
      } catch {
        if (!controller.signal.aborted) timeout = window.setTimeout(connect, 4000)
      }
    }
    connect()
    return () => { controller.abort(); window.clearTimeout(timeout) }
  }, [])

  const observe = useCallback((runId, snapshot) => {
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
  }, [dispatch, readSnapshot])

  const loadRun = useCallback(async (runId, accessToken, signal) => {
    const path = '/jobs/' + runId
    try {
      return await (await request(path, accessToken, { signal })).json()
    } catch (failure) {
      if (failure.status !== 404 || !await restoreRun(runId, accessToken, signal)) throw failure
      return await (await request(path, accessToken, { signal })).json()
    }
  }, [restoreRun])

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
  }, [dispatch, token, writeSnapshot])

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
  }, [authorized, runningId, token, observe, expire])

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
    const form = new FormData(event.currentTarget)
    form.set('tournament', form.has('tournament') ? 'true' : 'false')
    setSubmitting(true)
    setError('')
    try {
      const response = await request('/jobs', token, { method: 'POST', body: form })
      const accepted = await response.json()
      navigate({
        type: 'add-agent', id: accepted.id, title: agentTitle(form.get('brief')),
        status: accepted.status, chatId: crypto.randomUUID(),
      }, 'overview')
      setVerifiedToken(token.trim())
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
  }, [token])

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

  function followNextAction() {
    if (nextAction.target) {
      revealRunDetail(nextAction.target)
    } else {
      focusNextQuestion.current = true
      dispatch({ type: 'show', view: 'chat' })
    }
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
        {!sampleOpen && (
          <p role="status">{health ? (health.provider === 'cloudflare' ? 'Hosted inference' : 'Local inference') : 'Connecting to the API…'}</p>
        )}
      </header>

      <aside id="workspace-sidebar" className={`workspace-sidebar${sidebarOpen ? ' sidebar-open' : ''}`}>
        <WorkspaceSidebar
          agents={workspace.agents}
          active={sampleOpen ? null : active}
          historyLocked={historyLocked}
          canStartChat={canStartChat}
          sampleOpen={sampleOpen}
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
          {sampleOpen ? (
            <>
              <PublicSample />
              <button type="button" onClick={() => navigate({ type: 'build' }, 'overview')}>Build your own agent</button>
              {historyLocked && (
                <button className="open-workspace" type="button" onClick={() => { setPage('workspace'); focusContent() }}>
                  Open saved agents
                </button>
              )}
            </>
          ) : (
            <>
              {reviewerRequired && (
                <form className="reviewer-access" onSubmit={resumeHistory}>
                  <label htmlFor="reviewer-token">Reviewer access token</label>
                  <div className="reviewer-controls">
                    <input id="reviewer-token" type="password" value={token} onChange={(event) => setToken(event.target.value)} autoComplete="off" />
                    {historyLocked && (
                      <button disabled={!token.trim() || resuming || submitting || !ready}>
                        {resuming ? 'Reopening…' : 'Open saved agents'}
                      </button>
                    )}
                  </div>
                </form>
              )}
              {error && <p role="alert" className="workspace-error">{error}</p>}
              {ready && !durable && <p role="status">Browser storage is unavailable. Download the run ZIP to keep a copy of your agent.</p>}
              {ready && !active && (
                <BuildForm
                  onSubmit={build}
                  disabled={!health || (reviewerRequired && !token.trim()) || busy || resuming}
                  submitting={submitting}
                  running={Boolean(runningId)}
                />
              )}
              {active && historyLocked && <p role="status">Enter the reviewer token to open the agents saved in this browser.</p>}
              {active && agent && authorized && (
                <>
                  <div className="agent-heading">
                    <h2>{agent.title}</h2>
                    {!expired && version.hasAgent && (
                      <nav className="agent-views" aria-label="Agent views">
                        <button type="button" onClick={() => dispatch({ type: 'show', view: 'overview' })} aria-current={!showChat ? 'page' : undefined}>Build results</button>
                        <button type="button" onClick={() => dispatch({ type: 'show', view: 'chat' })} aria-current={showChat ? 'page' : undefined}>Chat</button>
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
                  {job && !showChat && (
                    <>
                      {nextAction && (
                        <div className="run-next-action">
                          <button type="button" onClick={followNextAction} disabled={busy && nextAction.target === 'revision-source-files'}>
                            {nextAction.label}
                          </button>
                        </div>
                      )}
                      <DocumentReadiness report={job.document_readiness} />
                      {job.status === 'completed' && (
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
                      )}
                      {job.revision ? (
                        <details>
                          <summary>Replay against the previous test expectations and download</summary>
                          <Results job={job} onDownload={download} downloading={downloading} />
                        </details>
                      ) : <Results job={job} onDownload={download} downloading={downloading} />}
                      <RunProgress job={job} error={pollError?.runId === activeId ? pollError.message : null} />
                    </>
                  )}
                  {(expired || (showChat && job?.has_agent && chat)) && (
                    <>
                      {!expired && !version.approved && (
                        <p role="status">You’re trying a draft. The current agent is still available in the sidebar.</p>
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

createRoot(document.getElementById('root')).render(<App />)
