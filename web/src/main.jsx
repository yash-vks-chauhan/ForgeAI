import React, { useCallback, useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { selectSuggestions, SUGGESTION_SLOTS } from './suggestion-selection.js'
import './styles.css'

const apiBase = (import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')
const runStorageKey = 'forgeai.activeRun'

function savedRun() {
  try {
    return window.sessionStorage.getItem(runStorageKey)
  } catch {
    return null
  }
}

function rememberRun(id) {
  try {
    if (id) window.sessionStorage.setItem(runStorageKey, id)
    else window.sessionStorage.removeItem(runStorageKey)
  } catch {
    // The current run remains available in this page when storage is disabled.
  }
}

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

function App() {
  const [health, setHealth] = useState(null)
  const [token, setToken] = useState('')
  const [job, setJob] = useState(null)
  const [resumeId, setResumeId] = useState(savedRun)
  const [resuming, setResuming] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [downloading, setDownloading] = useState(false)
  const [chatting, setChatting] = useState(false)
  const [refilling, setRefilling] = useState(false)
  const [transcript, setTranscript] = useState([])
  const [question, setQuestion] = useState('')
  const questionInput = useRef(null)
  const draftSuggestion = useRef(null)
  const refillRun = useRef(null)
  const initialRefillRun = useRef(null)
  const [error, setError] = useState('')
  const [pollError, setPollError] = useState('')
  const running = job?.status === 'running'
  const jobId = job?.id
  const needsToken = health?.reviewer_token_required && !token.trim()
  const lastAnswer = transcript.at(-1)?.answer
  const selection = selectSuggestions(job?.suggested_questions || [], transcript)
  const suggestions = lastAnswer?.status === 'clarify' ? [] : selection.visible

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

  useEffect(() => {
    if (!running || !jobId) return undefined
    const controller = new AbortController()
    let timeout
    async function poll() {
      let next
      try {
        const response = await request(`/jobs/${jobId}`, token, { signal: controller.signal })
        next = await response.json()
        setJob(next)
        setPollError('')
      } catch (pollFailure) {
        if (controller.signal.aborted) return
        if (pollFailure.status === 404) {
          rememberRun(null)
          setJob((previous) => ({ ...previous, status: 'failed', error: pollFailure.message }))
          return
        }
        setPollError(pollFailure.message)
      }
      if (!controller.signal.aborted && (!next || next.status === 'running')) {
        timeout = window.setTimeout(poll, 1800)
      }
    }
    poll()
    return () => { controller.abort(); window.clearTimeout(timeout) }
  }, [jobId, running, token])

  async function resume() {
    setResuming(true)
    setError('')
    try {
      const response = await request(`/jobs/${resumeId}`, token)
      setJob(await response.json())
      setResumeId(null)
    } catch (failure) {
      if (failure.status === 404) {
        rememberRun(null)
        setResumeId(null)
        setError('This run has expired or the server restarted. Build a new agent to continue.')
      } else {
        setError(failure.message)
      }
    } finally {
      setResuming(false)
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
      rememberRun(accepted.id)
      setResumeId(null)
      setJob(accepted)
      setTranscript([])
      setQuestion('')
      draftSuggestion.current = null
      setPollError('')
      refillRun.current = null
      setRefilling(false)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setSubmitting(false)
    }
  }

  async function download() {
    setDownloading(true)
    setError('')
    try {
      const response = await request(`/jobs/${jobId}/download`, token)
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      link.download = `forgeai-${jobId.slice(0, 8)}.zip`
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setDownloading(false)
    }
  }

  const refillSuggestions = useCallback(async (turns) => {
    if (!job?.can_refill_suggestions || refillRun.current === jobId) return
    const { used, unusedCount } = selectSuggestions(job.suggested_questions || [], turns)
    if (unusedCount > SUGGESTION_SLOTS) return
    refillRun.current = jobId
    setRefilling(true)
    try {
      const response = await request(`/jobs/${jobId}/suggestions`, token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ used }),
      })
      const reserve = await response.json()
      setJob((previous) => previous?.id === jobId ? { ...previous, ...reserve } : previous)
    } catch {
      // The last verified suggestions remain available if the refill cannot run.
    } finally {
      if (refillRun.current === jobId) {
        refillRun.current = null
        setRefilling(false)
      }
    }
  }, [job, jobId, token])

  useEffect(() => {
    if (!job?.has_agent || initialRefillRun.current === jobId) return
    initialRefillRun.current = jobId
    void refillSuggestions([])
  }, [jobId, job?.has_agent, refillSuggestions])

  async function chat(event) {
    event.preventDefault()
    const asked = question.trim()
    if (!asked) return
    setChatting(true)
    setError('')
    try {
      const response = await request(`/jobs/${jobId}/chat`, token, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          question: asked,
          clarification_id: transcript.at(-1)?.answer.clarification_id,
        }),
      })
      const answer = await response.json()
      const turns = [...transcript, { question: asked, answer, suggestedQuestion: draftSuggestion.current }]
      setTranscript(turns)
      draftSuggestion.current = null
      setQuestion('')
      if (answer.status !== 'clarify') void refillSuggestions(turns)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setChatting(false)
    }
  }

  return (
    <main>
      <header>
        <h1>ForgeAI</h1>
        <p role="status">{health ? (health.provider === 'cloudflare' ? 'Hosted inference' : 'Local inference') : 'Connecting to the API…'}</p>
      </header>

      {error && <p role="alert">{error}</p>}
      {job && <Results job={job} onDownload={download} downloading={downloading} />}

      <section aria-labelledby="build-heading">
        <h2 id="build-heading">Build an agent</h2>
        {health?.reviewer_token_required && (
          <label htmlFor="reviewer-token">
            Reviewer access token
            <input id="reviewer-token" type="password" value={token} onChange={(event) => setToken(event.target.value)} autoComplete="off" />
          </label>
        )}
        {resumeId && (
          <div className="resume-run">
            <p>{health?.reviewer_token_required ? 'Enter your reviewer token to reopen your previous run.' : 'Your previous run can be reopened.'}</p>
            <button type="button" onClick={resume} disabled={!health || needsToken || resuming || submitting}>
              {resuming ? 'Reopening…' : 'Resume previous run'}
            </button>
          </div>
        )}
        <form onSubmit={build}>
          <label htmlFor="brief">Brief</label>
          <textarea id="brief" name="brief" rows="5" maxLength="4000" required />
          <label htmlFor="documents">Source documents</label>
          <input id="documents" name="files" type="file" accept=".pdf,.txt,.md,.csv,.json" multiple required aria-describedby="upload-limits" />
          <small id="upload-limits">PDF, TXT, MD or CSV. Add forgeai-sources.json for governed catalogues. Up to 12 files, 5 MB each and 12 MB total.</small>
          <label className="checkbox">
            <input type="checkbox" name="tournament" /> Compare two candidate prompts
          </label>
          <button disabled={!health || needsToken || running || resuming || submitting || chatting || downloading}>
            {submitting ? 'Uploading…' : running ? 'Building…' : 'Build agent'}
          </button>
        </form>
      </section>

      {job && (
        <section aria-labelledby="progress-heading">
          <h2 id="progress-heading">Run progress</h2>
          <p role="status">{job.error || pollError || (running ? 'Running' : job.status === 'failed' ? 'Failed' : 'Finished')}</p>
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
      )}
      <DocumentReadiness report={job?.document_readiness} />

      {job?.has_agent && (
        <section aria-labelledby="chat-heading">
          <h2 id="chat-heading">Chat with this agent</h2>
          {transcript.map(({ question: asked, answer }, index) => (
            <article key={index}>
              <h3>{asked}</h3>
              <p>{answer.text}</p>
              {answer.citations.length > 0 && (
                <ul aria-label="Sources">
                  {answer.citations.map((source) => <li key={source.id}>{source.name}, {source.locator}</li>)}
                </ul>
              )}
            </article>
          ))}
          {suggestions.length > 0 && (
            <div className="suggested-questions" aria-labelledby="suggested-questions-heading">
              <h3 id="suggested-questions-heading">Suggested questions</h3>
              <ul>
                {suggestions.map(({ question: suggested }) => (
                  <li key={suggested}>
                    <button
                      type="button"
                      disabled={chatting || submitting}
                      onClick={() => {
                        draftSuggestion.current = suggested
                        setQuestion(suggested)
                        questionInput.current?.focus()
                      }}
                    >
                      {suggested}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {refilling && selection.unusedCount < SUGGESTION_SLOTS && (
            <p role="status"><small>Finding more questions from your files…</small></p>
          )}
          <form onSubmit={chat}>
            <label htmlFor="question">Question</label>
            <textarea
              id="question"
              ref={questionInput}
              rows={2}
              value={question}
              onChange={(event) => {
                const value = event.target.value
                if (!value.trim()) draftSuggestion.current = null
                setQuestion(value)
              }}
              maxLength={2000}
              aria-describedby="question-format"
              required
            />
            <small id="question-format">
              {transcript.at(-1)?.answer.clarification_id
                ? 'Reply with one of the items above to continue your request.'
                : 'For multiple questions, number each one on a separate line.'}
            </small>
            <button disabled={chatting || submitting || !question.trim()}>{chatting ? 'Answering…' : 'Ask'}</button>
          </form>
        </section>
      )}
    </main>
  )
}

createRoot(document.getElementById('root')).render(<App />)
