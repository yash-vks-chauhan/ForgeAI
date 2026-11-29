import React, { useEffect, useRef, useState } from 'react'
import { acceptedSourceFiles, maxBriefLength, sourceSizeLabel, uploadSizeError, validateSourceSelection } from './build-inputs.js'
import libraryBrief from '../../examples/library/brief.md?raw'
import borrowing from '../../examples/library/docs/borrowing.md?raw'
import membership from '../../examples/library/docs/membership.md?raw'
import rentalBrief from '../../examples/rental/brief.md?raw'
import rateCard from '../../examples/rental/docs/rate-card.csv?raw'
import rentalTerms from '../../examples/rental/docs/rental-terms.md?raw'
import { BookOpen, Package, Plus, SlidersHorizontal, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { InputGroup, InputGroupAddon, InputGroupTextarea } from '@/components/ui/input-group'
import { FileRow } from './Brand.jsx'
import { DocumentBackdrop } from './backdrops.jsx'
import graphiteDocuments from '../design/forgeai-source-documents.svg'
import silverDocuments from '../design/forgeai-source-documents-dark.svg'

const starters = [
  {
    name: 'Library example', icon: BookOpen,
    brief: libraryBrief,
    files: [
      ['borrowing.md', borrowing, 'text/markdown'],
      ['membership.md', membership, 'text/markdown'],
    ],
  },
  {
    name: 'Equipment rental example', icon: Package,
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

export function BuildForm({ draft, onDraftChange, onSubmit, disabled, blockedReason, submitting, running, dark }) {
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
    <section className="builder-panel" aria-labelledby="build-heading">
      <div className="page-title builder-title">
        <h1 id="build-heading">Build an agent</h1>
        <p>Describe its job and add the documents it can use.</p>
      </div>
      <form className="builder-form" onSubmit={submit} noValidate>
        <div className="build-field">
          <label htmlFor="brief">Agent brief</label>
          <InputGroup className="brief-composer">
            <InputGroupTextarea
              ref={briefInput} id="brief" name="brief" rows={3} maxLength={maxBriefLength}
              placeholder="What should your agent help with?"
              value={brief} onChange={(event) => onDraftChange({ ...draft, brief: event.target.value })}
              required disabled={submitting} aria-invalid={Boolean(briefError) || undefined}
              aria-describedby={briefError ? 'brief-error' : undefined}
            />
            <InputGroupAddon align="block-end" className="builder-starters">
              {starters.map(({ icon: Icon, ...starter }) => (
                <Button key={starter.name} type="button" size="sm" variant="secondary" disabled={submitting} onClick={() => loadStarter(starter)}>
                  <Icon aria-hidden="true" />{starter.name}
                </Button>
              ))}
            </InputGroupAddon>
          </InputGroup>
          {briefError && <p id="brief-error" className="build-field-error" role="alert">{briefError}</p>}
        </div>
        <div className="build-field" role="group" aria-labelledby="build-documents-label">
          <div className="source-field-heading">
            <label id="build-documents-label" htmlFor="documents">Source documents</label>
            {files.length > 0 && <span className="file-count">{files.length} of 12 files</span>}
          </div>
          <div className="drop-zone" data-over={dragging}
            onDragOver={(event) => {
              if (!event.dataTransfer.types.includes('Files')) return
              event.preventDefault()
              if (!submitting) setDragging(true)
            }}
            onDragLeave={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false)
            }}
            onDrop={dropFiles}
          >
            <DocumentBackdrop dark={dark} />
            <img className="source-art" src={dark ? silverDocuments : graphiteDocuments} alt="" width={58} height={58} draggable={false} />
            <div className="drop-zone-copy">
              <p>Drop documents here</p>
              <p className="muted-copy" id="upload-limits">PDF, TXT, MD, CSV, or forgeai-sources.json. Up to 12 files, 5 MB each and 12 MB total.</p>
            </div>
            <input
              ref={fileInput} id="documents" name="files" type="file" accept={acceptedSourceFiles} multiple hidden disabled={submitting}
              onChange={(event) => {
                addFiles(Array.from(event.target.files))
                event.target.value = ''
              }}
            />
            <Button ref={fileButton} type="button" variant="outline" size="sm" className="choose-files" onClick={() => fileInput.current?.click()}
              disabled={submitting} aria-invalid={sourcesMissing || Boolean(sizeError) || undefined}
              aria-describedby={`upload-limits${sourcesMissing ? ' source-required' : ''}${sizeError ? ' source-size-error' : ''}`}
            ><Plus aria-hidden="true" /> Choose files</Button>
          </div>
          {files.length > 0 && (
            <ul className="document-list" aria-label="Selected source documents">
              {files.map((file) => (
                <FileRow key={file.name} name={file.name}>
                  <small>{sourceSizeLabel(file.size)}</small>
                  {!file.name.toLowerCase().endsWith('.pdf') && (
                    <Button type="button" variant="ghost" size="xs"
                      aria-label={`${previewFile === file ? 'Close preview of' : 'Preview'} ${file.name}`}
                      aria-expanded={previewFile === file}
                      aria-controls={previewFile === file ? 'build-source-preview' : undefined}
                      onClick={() => setPreviewFile(previewFile === file ? null : file)}
                    >{previewFile === file ? 'Close preview' : 'Preview'}</Button>
                  )}
                  <Button type="button" variant="ghost" size="icon-sm" aria-label={`Remove ${file.name}`} disabled={submitting}
                    onClick={() => {
                      setFileErrors([])
                      if (previewFile === file) setPreviewFile(null)
                      onDraftChange({ ...draft, files: files.filter((item) => item !== file) })
                      fileButton.current?.focus()
                    }}
                  ><X aria-hidden="true" /></Button>
                  {previewFile === file && <SourcePreview file={file} />}
                </FileRow>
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
        <div className="builder-footer">
          <details className="build-advanced" open={showAdvanced} onToggle={(event) => setShowAdvanced(event.currentTarget.open)}>
            <summary><SlidersHorizontal size={15} aria-hidden="true" />Advanced options</summary>
            <label className="checkbox">
              <input
                type="checkbox" name="tournament" checked={tournament} disabled={submitting}
                onChange={(event) => onDraftChange({ ...draft, tournament: event.target.checked })}
              />
              Compare two candidate prompts
            </label>
          </details>
          <Button type="submit" size="lg" disabled={disabled || submitting || running}>
            {submitting ? 'Uploading…' : running ? 'Building…' : 'Build agent'}
          </Button>
        </div>
        {blockedReason && <small role="status">{blockedReason}</small>}
      </form>
    </section>
  )
}
