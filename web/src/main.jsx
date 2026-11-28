import React, { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { selectSuggestions, SUGGESTION_SLOTS } from './suggestion-selection.js'
import { AgentChat } from './AgentChat.jsx'
import { WorkspaceSidebar } from './WorkspaceSidebar.jsx'
import { agentTitle, readWorkspace, workspaceReducer, writeWorkspace } from './workspace-session.js'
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
      <h2 id="readiness-heading">Document readiness</h2>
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
      <h2 id="results-heading">Results</h2>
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
            <ul>{partial.failures.map((item) => <li key={item.case_id}>{item.question || item.case_id} — {item.reason}</li>)}</ul>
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
            <li key={item.case_id}>
              {item.question || item.case_id} — {item.reason}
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
        <textarea id="brief" name="brief" rows="5" maxLength="4000" required />
        <label htmlFor="documents">Source documents</label>
        <input id="documents" name="files" type="file" accept=".pdf,.txt,.md,.csv,.json" multiple required aria-describedby="upload-limits" />
        <small id="upload-limits">PDF, TXT, MD or CSV. Add forgeai-sources.json for governed catalogues. Up to 12 files, 5 MB each and 12 MB total.</small>
        <label className="checkbox">
          <input type="checkbox" name="tournament" /> Compare two candidate prompts
        </label>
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

function App() {
  const [workspace, dispatch] = useReducer(workspaceReducer, null, () => {
    try {
      return readWorkspace(window.sessionStorage)
    } catch {
      return readWorkspace(null)
    }
  })
  const [storageAvailable, setStorageAvailable] = useState(true)
  const [health, setHealth] = useState(null)
  const [token, setToken] = useState('')
  const [verifiedToken, setVerifiedToken] = useState(null)
  const [snapshots, setSnapshots] = useState({})
  const [drafts, setDrafts] = useState({})
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [resuming, setResuming] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [answeringChat, setAnsweringChat] = useState(null)
  const [refilling, setRefilling] = useState([])
  const [error, setError] = useState('')
  const [pollError, setPollError] = useState(null)
  const questionInput = useRef(null)
  const content = useRef(null)
  const active = workspace.active
  const selected = useRef(active)
  selected.current = active
  const refillRuns = useRef(new Set())
  const initialRefills = useRef(new Set())

  const agent = workspace.agents.find((item) => item.id === active?.runId)
  const chat = agent?.chats.find((item) => item.id === active.chatId)
  const job = snapshots[agent?.id]
  const turns = chat?.turns || []
  const draft = drafts[chat?.id] || emptyDraft
  const runningId = workspace.agents.find((item) => item.status === 'running')?.id
  const expired = agent?.status === 'expired'
  const checkSelected = Boolean(agent && !expired && agent.status !== 'running')
  const reviewerRequired = health?.reviewer_token_required
  const authorized = Boolean(health && (!reviewerRequired || (token.trim() && token.trim() === verifiedToken)))
  const historyLocked = workspace.agents.length > 0 && !authorized
  const canStartChat = authorized && !expired && Boolean(job?.has_agent)
  const showChat = expired || (active?.view === 'chat' && agent?.hasAgent)
  const busy = Boolean(runningId || answeringChat || submitting || downloading)

  useEffect(() => {
    try {
      setStorageAvailable(writeWorkspace(window.sessionStorage, workspace))
    } catch {
      setStorageAvailable(false)
    }
  }, [workspace])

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
    setSnapshots((previous) => ({ ...previous, [runId]: snapshot }))
    dispatch({ type: 'status', runId, status: snapshot.status, hasAgent: snapshot.has_agent })
  }, [])

  const expire = useCallback((runId) => {
    dispatch({ type: 'status', runId, status: 'expired' })
    setSnapshots((previous) => {
      const { [runId]: _expired, ...remaining } = previous
      return remaining
    })
  }, [])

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

  const activeId = agent?.id
  useEffect(() => {
    if (!authorized || !activeId || !checkSelected) return undefined
    const controller = new AbortController()
    async function reopen() {
      try {
        const response = await request('/jobs/' + activeId, token, { signal: controller.signal })
        const result = await response.json()
        if (!controller.signal.aborted) observe(activeId, result)
      } catch (failure) {
        if (controller.signal.aborted) return
        if (failure.status === 404) expire(activeId)
        else setError(failure.message)
      }
    }
    reopen()
    return () => controller.abort()
  }, [authorized, activeId, checkSelected, token, observe, expire])

  function navigate(action, view) {
    dispatch({ ...action, view })
    setSidebarOpen(false)
    setError('')
    window.requestAnimationFrame(() => content.current?.focus())
  }

  async function resumeHistory(event) {
    event.preventDefault()
    const target = agent || workspace.agents[0]
    if (!target || !token.trim()) return
    setResuming(true)
    setError('')
    try {
      const response = await request('/jobs/' + target.id, token)
      observe(target.id, await response.json())
      setVerifiedToken(token.trim())
    } catch (failure) {
      if (failure.status !== 404) {
        setError(failure.message)
        return
      }
      // The API checks the reviewer token before returning a missing-run response.
      setVerifiedToken(token.trim())
      expire(target.id)
    } finally {
      setResuming(false)
    }
    if (!active) navigate({ type: 'select-chat', runId: target.id, chatId: target.chats[0].id }, 'chat')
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

  async function download() {
    const runId = agent.id
    setDownloading(true)
    setError('')
    try {
      const response = await request('/jobs/' + runId + '/download', token)
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = 'forgeai-' + runId.slice(0, 8) + '.zip'
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (failure) {
      if (failure.status === 404) {
        try {
          await request('/jobs/' + runId, token)
        } catch (lookup) {
          if (lookup.status === 404) expire(runId)
        }
      }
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
      setSnapshots((previous) => previous[runId]
        ? { ...previous, [runId]: { ...previous[runId], ...reserve } } : previous)
    } catch {
      // Existing verified suggestions can still be used.
    } finally {
      refillRuns.current.delete(runId)
      setRefilling((previous) => previous.filter((id) => id !== runId))
    }
  }, [token])

  useEffect(() => {
    if (!authorized || !job?.has_agent || initialRefills.current.has(job.id)) return
    initialRefills.current.add(job.id)
    void refillSuggestions(job, turns)
  }, [authorized, job, turns, refillSuggestions])

  function updateDraft(next) {
    setDrafts((previous) => ({ ...previous, [chat.id]: next }))
  }

  async function ask(event) {
    event.preventDefault()
    const asked = draft.text.trim()
    if (!asked || busy || !canStartChat) return
    const { runId, chatId } = active
    setAnsweringChat(chatId)
    setError('')
    try {
      const response = await request('/jobs/' + runId + '/chat', token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question: asked,
          clarification_id: turns.at(-1)?.answer.clarification_id,
        }),
      })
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
        <p role="status">{health ? (health.provider === 'cloudflare' ? 'Hosted inference' : 'Local inference') : 'Connecting to the API…'}</p>
      </header>

      <aside id="workspace-sidebar" className={`workspace-sidebar${sidebarOpen ? ' sidebar-open' : ''}`}>
        <WorkspaceSidebar
          agents={workspace.agents}
          active={active}
          historyLocked={historyLocked}
          canStartChat={canStartChat}
          onBuild={() => navigate({ type: 'build' }, 'overview')}
          onNewChat={() => navigate({ type: 'new-chat', runId: agent.id, chatId: crypto.randomUUID() }, 'chat')}
          onSelectChat={(runId, chatId) => navigate({ type: 'select-chat', runId, chatId }, 'chat')}
        />
      </aside>

      <main className="workspace-main" ref={content} tabIndex={-1}>
        <div className="workspace-content">
          {reviewerRequired && (
            <form className="reviewer-access" onSubmit={resumeHistory}>
              <label htmlFor="reviewer-token">Reviewer access token</label>
              <div className="reviewer-controls">
                <input id="reviewer-token" type="password" value={token} onChange={(event) => setToken(event.target.value)} autoComplete="off" />
                {historyLocked && (
                  <button disabled={!token.trim() || resuming || submitting}>
                    {resuming ? 'Reopening…' : 'Resume previous run'}
                  </button>
                )}
              </div>
            </form>
          )}
          {error && <p role="alert" className="workspace-error">{error}</p>}
          {!storageAvailable && <p role="status">Browser storage is unavailable. Refreshing may clear your chat history.</p>}

          {!active && (
            <BuildForm
              onSubmit={build}
              disabled={!health || (reviewerRequired && !token.trim()) || busy || resuming}
              submitting={submitting}
              running={Boolean(runningId)}
            />
          )}
          {active && historyLocked && <p role="status">Reopen your saved conversation with the reviewer token.</p>}
          {active && authorized && (
            <>
              <div className="agent-heading">
                <h2>{agent.title}</h2>
                {!expired && agent.hasAgent && (
                  <nav className="agent-views" aria-label="Agent views">
                    <button type="button" onClick={() => dispatch({ type: 'show', view: 'overview' })} aria-current={!showChat ? 'page' : undefined}>Build results</button>
                    <button type="button" onClick={() => dispatch({ type: 'show', view: 'chat' })} aria-current={showChat ? 'page' : undefined}>Chat</button>
                  </nav>
                )}
              </div>
              {!expired && !job && <p role="status">Reopening the agent…</p>}
              {job && !showChat && (
                <>
                  <Results job={job} onDownload={download} downloading={downloading} />
                  <RunProgress job={job} error={pollError?.runId === agent.id ? pollError.message : null} />
                  <DocumentReadiness report={job.document_readiness} />
                </>
              )}
              {(expired || (showChat && job?.has_agent)) && (
                <AgentChat
                  key={chat.id}
                  turns={turns}
                  job={job}
                  expired={expired}
                  draft={draft}
                  onDraft={updateDraft}
                  questionInput={questionInput}
                  onSubmit={ask}
                  answering={answeringChat === chat.id}
                  refilling={refilling.includes(agent.id)}
                  disabled={!canStartChat || busy}
                />
              )}
            </>
          )}
        </div>
      </main>
    </div>
  )
}

createRoot(document.getElementById('root')).render(<App />)
