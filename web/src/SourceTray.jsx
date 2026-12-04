import { useEffect, useId, useRef, useState } from 'react'
import { Plus, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { FileRow } from './Brand.jsx'
import { DocumentBackdrop } from './backdrops.jsx'
import { DocumentSkeleton } from './LoadingSkeleton.jsx'
import graphiteDocuments from '../design/forgeai-source-documents.svg'
import silverDocuments from '../design/forgeai-source-documents-dark.svg'
import { acceptedSourceFiles, maxSourceFiles, sourceSizeLabel, uploadSizeError, validateSourceSelection } from './build-inputs.js'

const previewBytes = 8 * 1024

function SourcePreview({ file, id }) {
  const [preview, setPreview] = useState(null)
  const pdf = /\.pdf$/i.test(file.name)

  useEffect(() => {
    if (pdf) {
      const url = URL.createObjectURL(new Blob([file], { type: 'application/pdf' }))
      setPreview({ url })
      return () => URL.revokeObjectURL(url)
    }
    let open = true
    file.slice(0, previewBytes).text().then(
      (text) => { if (open) setPreview({ text }) },
      () => { if (open) setPreview({ error: 'This file could not be previewed.' }) },
    )
    return () => { open = false }
  }, [file, pdf])

  return (
    <div id={id} className="build-source-preview" role="region" aria-label={`Preview of ${file.name}`}>
      {!preview ? <DocumentSkeleton label="Opening preview…" />
        : preview.error ? <p role="status">{preview.error}</p>
          : pdf ? (
            <>
              <object data={preview.url} type="application/pdf" aria-label={file.name} className="local-pdf">
                <p>Your browser can open this PDF in a separate tab.</p>
              </object>
              <a href={preview.url} target="_blank" rel="noopener noreferrer">Open PDF in a new tab</a>
            </>
          ) : (
            <>
              {file.size > previewBytes && <small>Showing the first {sourceSizeLabel(previewBytes)}.</small>}
              <pre className="forge-reveal" tabIndex={0}>{preview.text}</pre>
            </>
          )}
    </div>
  )
}

export function SourceTray({
  files, onFiles, dark, brief = '', disabled, requiredError, chooseRef, existing, sampleSource,
}) {
  const id = useId()
  const chooser = useRef(null)
  const [dragging, setDragging] = useState(false)
  const [preview, setPreview] = useState(null)
  const [previewOpen, setPreviewOpen] = useState(false)
  const [selectionErrors, setSelectionErrors] = useState(null)
  const errors = files === selectionErrors?.files ? selectionErrors.messages : []
  const sizeError = uploadSizeError(files, brief)
  const revision = existing !== undefined
  const currentNames = new Set((existing ?? []).map(({ path }) => path.toLowerCase()))

  function addFiles(incoming) {
    if (!incoming.length || disabled) return
    const messages = validateSourceSelection(files, incoming, brief)
    if (revision && messages.length === 0) {
      const names = new Set([...currentNames, ...[...files, ...incoming].map(({ name }) => name.toLowerCase())])
      if (names.size > maxSourceFiles) messages.push(`The updated agent can have up to ${maxSourceFiles} source files.`)
    }
    setSelectionErrors({ files, messages })
    if (!messages.length) onFiles([...files, ...incoming])
  }

  return (
    <div className="build-field" role="group" aria-labelledby={`${id}-label`}>
      <div className="source-field-heading">
        <label id={`${id}-label`} htmlFor={`${id}-files`}>{revision ? 'Added or replacement source files' : 'Source documents'}</label>
        {files.length > 0 && <span className="file-count">{files.length} {revision ? 'selected' : `of ${maxSourceFiles} files`}</span>}
      </div>
      <div className="drop-zone" data-over={dragging}
        onDragOver={(event) => {
          if (!event.dataTransfer.types.includes('Files')) return
          event.preventDefault()
          if (!disabled) setDragging(true)
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false)
        }}
        onDrop={(event) => {
          event.preventDefault()
          setDragging(false)
          addFiles(Array.from(event.dataTransfer.files))
        }}>
        <DocumentBackdrop dark={dark} />
        <img className="source-art" src={dark ? silverDocuments : graphiteDocuments} alt="" width={58} height={58} draggable={false} />
        <div className="drop-zone-copy">
          <p><span className="source-mouse-label">Drop documents here</span><span className="source-touch-label">Add documents</span></p>
          <p className="muted-copy" id={`${id}-limits`}>PDF, TXT, MD, CSV, or forgeai-sources.json. Up to 12 files, 5 MB each and 12 MB per upload.</p>
        </div>
        <input ref={chooser} id={`${id}-files`} type="file" accept={acceptedSourceFiles} multiple hidden disabled={disabled}
          onChange={(event) => {
            addFiles(Array.from(event.target.files))
            event.target.value = ''
          }} />
        <Button ref={chooseRef} type="button" variant="outline" size="sm" className="choose-files" disabled={disabled}
          aria-invalid={requiredError || Boolean(sizeError) || undefined}
          aria-describedby={`${id}-limits${requiredError ? ` ${id}-required` : ''}${sizeError ? ` ${id}-size` : ''}`}
          onClick={() => chooser.current?.click()}><Plus aria-hidden="true" />Choose files</Button>
      </div>
      {files.length > 0 && (
        <ul className="document-list" aria-label="Selected source documents">
          {files.map((file) => {
            const expanded = preview === file && previewOpen
            return (
              <FileRow key={file.name} name={file.name}>
                {revision && <span className="document-status">{currentNames.has(file.name.toLowerCase()) ? 'Replace' : 'Add'}</span>}
                <small>{sourceSizeLabel(file.size)}</small>
                <Button type="button" variant="ghost" size="xs"
                  aria-label={`${expanded ? 'Close preview of' : 'Preview'} ${file.name}`}
                  aria-expanded={expanded}
                  aria-controls={preview === file ? `${id}-preview` : undefined}
                  onClick={() => { setPreview(file); setPreviewOpen(!expanded) }}>{expanded ? 'Close preview' : 'Preview'}</Button>
                <Button type="button" variant="ghost" size="icon-sm" aria-label={`Remove ${file.name}`} disabled={disabled}
                  onClick={() => {
                    if (preview === file) setPreview(null)
                    onFiles(files.filter((item) => item !== file))
                    chooseRef.current?.focus()
                  }}><X aria-hidden="true" /></Button>
                {preview === file && <div className="workspace-disclosure local-preview-disclosure" data-expanded={expanded}
                  inert={!expanded} aria-hidden={!expanded}>
                  <div className="workspace-disclosure-clip"><SourcePreview file={file} id={`${id}-preview`} /></div>
                </div>}
              </FileRow>
            )
          })}
        </ul>
      )}
      {sampleSource && !files.some(file => file.name.toLowerCase() === sampleSource.name.toLowerCase()) && (
        <Button type="button" variant="outline" size="sm" disabled={disabled} onClick={() => {
          addFiles([new File([sampleSource.text], sampleSource.name, { type: 'text/markdown' })])
          chooseRef.current?.focus()
        }}>{sampleSource.label}</Button>
      )}
      {errors.length > 0 && <ul className="build-field-error detail-list" role="alert">
        {errors.map((error) => <li key={error}>{error}</li>)}
      </ul>}
      {requiredError && <p id={`${id}-required`} className="build-field-error" role="alert">Add at least one source document.</p>}
      {sizeError && <p id={`${id}-size`} className="build-field-error" role="alert">{sizeError}</p>}
    </div>
  )
}
