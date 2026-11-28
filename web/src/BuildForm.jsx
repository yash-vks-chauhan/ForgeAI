import React, { useEffect, useRef, useState } from 'react'
import { acceptedSourceFiles, maxBriefLength, sourceSizeLabel, uploadSizeError, validateSourceSelection } from './build-inputs.js'
import libraryBrief from '../../examples/library/brief.md?raw'
import borrowing from '../../examples/library/docs/borrowing.md?raw'
import membership from '../../examples/library/docs/membership.md?raw'
import rentalBrief from '../../examples/rental/brief.md?raw'
import rateCard from '../../examples/rental/docs/rate-card.csv?raw'
import rentalTerms from '../../examples/rental/docs/rental-terms.md?raw'
import './build-form.css'

const starters = [
  {
    name: 'Library assistant',
    brief: libraryBrief,
    files: [
      ['borrowing.md', borrowing, 'text/markdown'],
      ['membership.md', membership, 'text/markdown'],
    ],
  },
  {
    name: 'Equipment rental assistant',
    brief: rentalBrief,
    files: [
      ['rate-card.csv', rateCard, 'text/csv'],
      ['rental-terms.md', rentalTerms, 'text/markdown'],
    ],
  },
]

const previewBytes = 8 * 1024

function SourcePreview({ file }) {
  const [text, setText] = useState(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let open = true
    file.slice(0, previewBytes).text().then((content) => {
      if (open) setText(content)
    }, () => {
      if (open) setFailed(true)
    })
    return () => { open = false }
  }, [file])

  return (
    <div id="build-source-preview" className="build-source-preview" role="region" aria-label={`Preview of ${file.name}`}>
      {failed ? <p role="status">This file could not be previewed.</p> : text === null ? <p role="status">Opening preview…</p> : (
        <>
          {file.size > previewBytes && <small>Showing the first {sourceSizeLabel(previewBytes)}.</small>}
          <pre tabIndex={0}>{text}</pre>
        </>
      )}
    </div>
  )
}

export function BuildForm({ draft, onDraftChange, onSubmit, disabled, blockedReason, submitting, running }) {
  const [fileErrors, setFileErrors] = useState([])
  const [attempted, setAttempted] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [previewFile, setPreviewFile] = useState(null)
  const [showAdvanced, setShowAdvanced] = useState(draft.tournament)
  const briefInput = useRef(null)
  const fileInput = useRef(null)
  const fileButton = useRef(null)
  const { brief, files, tournament } = draft
  const briefProblem = !brief.trim() ? 'Enter a brief.' :
    brief.length > maxBriefLength ? `Keep the brief within ${maxBriefLength.toLocaleString()} characters.` : null
  const briefError = attempted && briefProblem
  const sourcesMissing = attempted && !files.length
  const sizeError = uploadSizeError(files, brief)

  function addFiles(incoming) {
    if (!incoming.length || submitting) return
    const errors = validateSourceSelection(files, incoming, brief)
    setFileErrors(errors)
    if (!errors.length) onDraftChange({ ...draft, files: [...files, ...incoming] })
  }

  function loadStarter(starter) {
    const exampleFiles = starter.files.map(([name, content, type]) => new File([content], name, { type }))
    onDraftChange({ ...draft, brief: starter.brief.trim(), files: exampleFiles })
    setFileErrors([])
    setAttempted(false)
    briefInput.current?.focus()
  }

  function submit(event) {
    event.preventDefault()
    if (disabled || submitting || running) return
    if (briefProblem || !files.length || sizeError) {
      setAttempted(true)
      if (briefProblem) briefInput.current?.focus()
      else fileButton.current?.focus()
      return
    }
    onSubmit(event)
  }

  function dropFiles(event) {
    event.preventDefault()
    setDragging(false)
    addFiles(Array.from(event.dataTransfer.files))
  }

  return (
    <section className="build-panel" aria-labelledby="build-heading">
      <h2 id="build-heading">Build an agent</h2>
      <p>Describe what your agent should do and add the documents it should use to answer.</p>
      {!brief && !files.length && (
        <div className="build-starters" aria-label="Start with a fictional example" role="group">
          <strong>Start with an example</strong>
          <p>Load a brief and its sample files, then review them before building.</p>
          <div className="build-starter-actions">
            {starters.map((starter) => (
              <button key={starter.name} type="button" disabled={submitting} onClick={() => loadStarter(starter)}>
                {starter.name}
              </button>
            ))}
          </div>
        </div>
      )}
      <form className="build-form" onSubmit={submit} noValidate>
        <div className="build-fields">
          <label htmlFor="brief">Brief</label>
          <small id="brief-help">Describe who will use the agent, what it should answer, and what it should decline.</small>
          <textarea
            ref={briefInput} id="brief" name="brief" rows="5" maxLength={maxBriefLength}
            placeholder="Help readers understand membership and borrowing. Cite the policy and decline requests to change an account."
            value={brief} onChange={(event) => onDraftChange({ ...draft, brief: event.target.value })}
            required disabled={submitting} aria-invalid={Boolean(briefError) || undefined}
            aria-describedby={`brief-help${briefError ? ' brief-error' : ''}`}
          />
          {briefError && <p id="brief-error" className="build-field-error" role="alert">{briefError}</p>}
        </div>
        <div className="build-fields" role="group" aria-labelledby="build-documents-label">
          <span id="build-documents-label" className="build-field-label">Source documents</span>
          <div
            className={`build-drop-area${dragging ? ' build-drop-active' : ''}`}
            onDragOver={(event) => {
              if (event.dataTransfer.types.includes('Files')) {
                event.preventDefault()
                if (!submitting) setDragging(true)
              }
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={dropFiles}
          >
            <input
              ref={fileInput} id="documents" name="files" type="file" aria-label="Source documents"
              accept={acceptedSourceFiles} multiple hidden disabled={submitting}
              onChange={(event) => {
                addFiles(Array.from(event.target.files))
                event.target.value = ''
              }}
            />
            <button
              ref={fileButton} type="button" className="build-choose" onClick={() => fileInput.current?.click()}
              disabled={submitting} aria-invalid={sourcesMissing || Boolean(sizeError) || undefined}
              aria-describedby={`upload-limits${sourcesMissing ? ' source-required' : ''}${sizeError ? ' source-size-error' : ''}`}
            >Choose files</button>
            <span>or drop them here</span>
          </div>
          <small id="upload-limits">PDF, TXT, MD, CSV, or forgeai-sources.json. Up to 12 files, 5 MB each, with 12 MB for the full upload.</small>
          {files.length > 0 && (
            <ul className="build-source-list" aria-label="Selected source documents">
              {files.map((file) => (
                <li key={file.name}>
                  <span className="build-source-name">{file.name}</span>
                  <small>{sourceSizeLabel(file.size)}</small>
                  {!file.name.toLowerCase().endsWith('.pdf') && (
                    <button
                      type="button" className="build-source-action"
                      aria-label={`${previewFile === file ? 'Close preview of' : 'Preview'} ${file.name}`}
                      aria-expanded={previewFile === file}
                      aria-controls={previewFile === file ? 'build-source-preview' : undefined}
                      onClick={() => setPreviewFile(previewFile === file ? null : file)}
                    >{previewFile === file ? 'Close preview' : 'Preview'}</button>
                  )}
                  <button
                    type="button" className="build-source-action" aria-label={`Remove ${file.name}`} disabled={submitting}
                    onClick={() => {
                      setFileErrors([])
                      if (previewFile === file) setPreviewFile(null)
                      onDraftChange({ ...draft, files: files.filter((item) => item !== file) })
                      fileButton.current?.focus()
                    }}
                  >Remove</button>
                  {previewFile === file && <SourcePreview file={file} />}
                </li>
              ))}
            </ul>
          )}
          {fileErrors.length > 0 && (
            <div className="build-field-error" role="alert">
              <p>No files from that selection were added.</p>
              <ul>{fileErrors.map((error, index) => <li key={index}>{error}</li>)}</ul>
            </div>
          )}
          {sourcesMissing && <p id="source-required" className="build-field-error" role="alert">Add at least one source document.</p>}
          {sizeError && <p id="source-size-error" className="build-field-error" role="alert">{sizeError}</p>}
        </div>
        <details className="build-advanced" open={showAdvanced} onToggle={(event) => setShowAdvanced(event.currentTarget.open)}>
          <summary>Advanced build options</summary>
          <label className="checkbox">
            <input
              type="checkbox" name="tournament" checked={tournament} disabled={submitting}
              onChange={(event) => onDraftChange({ ...draft, tournament: event.target.checked })}
            />
            Compare two candidate prompts
          </label>
        </details>
        <div className="build-submit-panel">
          <button disabled={disabled || submitting || running}>
            {submitting ? 'Uploading…' : running ? 'Building…' : 'Build agent'}
          </button>
          {blockedReason && <small role="status">{blockedReason}</small>}
        </div>
      </form>
    </section>
  )
}
