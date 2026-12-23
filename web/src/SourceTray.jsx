import { useEffect, useId, useRef, useState } from 'react'
import { BookOpen, ChevronDown, FileText, Plus, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { FileRow } from './Brand.jsx'
import { DocumentBackdrop } from './backdrops.jsx'
import { DocumentSkeleton } from './LoadingSkeleton.jsx'
import documentArt from '../design/forgeai-readiness-documents.webp'
import { WorkspaceDetailPanel } from './WorkspaceDetailPanel.jsx'
import { DocumentText, sourceFormat } from './IndexedPreview.jsx'
import { acceptedSourceFiles, maxSourceFiles, sourceSizeLabel, uploadSizeError, validateSourceSelection } from './build-inputs.js'

const previewBytes = 8 * 1024

function SourcePreview({ file, id, inline = false }) {
  const [full, setFull] = useState(false)
  const [preview, setPreview] = useState(null)
  const pdf = /\.pdf$/i.test(file.name)

  useEffect(() => {
    if (pdf) {
      const url = URL.createObjectURL(new Blob([file], { type: 'application/pdf' }))
      setPreview({ url })
      return () => URL.revokeObjectURL(url)
    }
    let open = true
    const subset = full ? file : file.slice(0, previewBytes)
    subset.text().then(
      (text) => { if (open) setPreview({ text }) },
      () => { if (open) setPreview({ error: 'This file could not be previewed.' }) },
    )
    return () => { open = false }
  }, [file, pdf, full])

  return (
    <div id={id} className="build-source-preview" role="region" aria-label={`Preview of ${file.name}`}>
      {!inline && <div className="local-file-title"><FileText size={19} aria-hidden="true" />
        <div><h3>{file.name}</h3><p>{sourceFormat({ path: file.name })} · {sourceSizeLabel(file.size)}</p></div>
      </div>}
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
              <div className="local-excerpt" tabIndex={0}>
                {full ? <pre>{preview.text}</pre> : <DocumentText name={file.name} text={preview.text} />}
              </div>
              {file.size > previewBytes && <div className="local-file-footer">
                {!full && <small>Showing the first {sourceSizeLabel(previewBytes)}.</small>}
                <Button type="button" variant="outline" size="sm" aria-expanded={full}
                  onClick={() => { setPreview(null); setFull(!full) }}>
                  <BookOpen aria-hidden="true" />{full ? 'Show excerpt' : 'Read full document'}
                </Button>
              </div>}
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
  const previewButton = useRef(null)
  const art = useRef(null)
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
    if (!messages.length) {
      onFiles([...files, ...incoming])
      if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
        art.current?.animate([{ transform: 'none' }, { transform: 'translateY(-4px) rotate(-5deg)', offset: .35 }, { transform: 'none' }],
          { duration: 390, easing: 'cubic-bezier(.22,.72,.18,1)' })
      }
    }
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
        <img className="source-art" ref={art} src={documentArt} alt="" width={58} height={58} draggable={false} />
        <div className="drop-zone-copy">
          <p>{revision ? <><span className="source-mouse-label">Drop documents here</span><span className="source-touch-label">Add documents</span></> : 'Add documents'}</p>
          <p className="muted-copy" id={`${id}-limits`}>PDF, TXT, MD, CSV, or <span>forgeai-sources.json</span><br />Up to 12 files · 5&nbsp;MB each · 12&nbsp;MB total</p>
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
      {!revision && files.length > 0 && <WorkspaceDetailPanel title="Document preview" compact
        description="Preview the documents selected for this build." returnFocus={previewButton}
        open={previewOpen} onOpenChange={setPreviewOpen} initialId={preview?.name}
        sections={files.map((file, index) => ({
          id: file.name, label: file.name, icon: FileText, group: index === 0 ? 'Documents' : undefined,
          content: <SourcePreview file={file} id={id + '-preview'} />,
        }))} />}
      {files.length > 0 && (
        <ul className="document-list" aria-label="Selected source documents">
          {files.map((file) => {
            const expanded = preview === file && previewOpen
            return (
              <FileRow key={file.name} name={file.name}>
                {revision && <span className="document-status">{currentNames.has(file.name.toLowerCase()) ? 'Replace' : 'Add'}</span>}
                <small>{sourceSizeLabel(file.size)}</small>
                <Button type="button" variant="ghost" size="xs" className="file-preview-trigger"
                  aria-haspopup={revision ? undefined : 'dialog'}
                  aria-label={`${expanded ? 'Close preview of' : 'Preview'} ${file.name}`}
                  aria-expanded={expanded}
                  aria-controls={revision && preview === file ? `${id}-preview` : undefined}
                  onClick={event => { previewButton.current = event.currentTarget; setPreview(file); setPreviewOpen(!expanded) }}>
                  {expanded && revision ? 'Hide' : 'Preview'}{revision && <ChevronDown size={13} aria-hidden="true" />}
                </Button>
                <Button type="button" variant="ghost" size="icon-sm" aria-label={`Remove ${file.name}`} disabled={disabled}
                  onClick={() => {
                    if (preview === file) { setPreview(null); setPreviewOpen(false) }
                    onFiles(files.filter((item) => item !== file))
                    chooseRef.current?.focus()
                  }}><X aria-hidden="true" /></Button>
                {revision && preview === file && <div className="workspace-disclosure local-preview-disclosure" data-expanded={expanded}
                  inert={!expanded} aria-hidden={!expanded}>
                  <div className="workspace-disclosure-clip"><SourcePreview inline file={file} id={`${id}-preview`} /></div>
                </div>}
              </FileRow>
            )
          })}
        </ul>
      )}
      {sampleSource && !files.some(file => file.name.toLowerCase() === sampleSource.name.toLowerCase()) && (
        <Button type="button" variant="outline" size="sm" className="sample-schedule" disabled={disabled} onClick={() => {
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
