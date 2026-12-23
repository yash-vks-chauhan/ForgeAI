import { useEffect, useState } from 'react'
import { ArrowLeft, BookOpen, ChevronDown, Copy, FileText } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { DialogClose } from '@/components/ui/dialog'
import { useSheetResize, WorkspaceDetailPanel } from './WorkspaceDetailPanel.jsx'
import { DocumentSkeleton } from './LoadingSkeleton.jsx'

const formats = { md: 'Markdown', csv: 'CSV', pdf: 'PDF', txt: 'Plain text', json: 'JSON', source_policy: 'JSON' }

export function sourceFormat({ kind, path }) {
  const extension = path?.split('.').at(-1)?.toLowerCase()
  return formats[kind] ?? formats[extension] ?? 'Document'
}

function csvRows(text) {
  const rows = []
  let row = []
  let field = ''
  let quoted = false
  for (let index = 0; index < text.length; index++) {
    const character = text[index]
    if (character === '"' && quoted && text[index + 1] === '"') {
      field += '"'
      index++
    } else if (character === '"') {
      quoted = !quoted
    } else if (!quoted && [',', '\r', '\n'].includes(character)) {
      row.push(field)
      field = ''
      if (character !== ',') {
        if (character === '\r' && text[index + 1] === '\n') index++
        if (row.some(Boolean)) rows.push(row)
        row = []
      }
    } else {
      field += character
    }
  }
  if (field || row.length) rows.push([...row, field])
  return rows
}

export function DocumentText({ name, text, citedParagraph }) {
  if (/\.csv$/i.test(name)) {
    const [headers = [], ...rows] = csvRows(text)
    if (headers.length > 1) return (
      <div className="document-table-scroll forge-reveal" tabIndex={0} aria-label="Source table">
        <table aria-label={name}>
          <thead><tr>{headers.map((cell, index) => <th key={index} scope="col">{cell}</th>)}</tr></thead>
          <tbody>{rows.map((row, index) => <tr key={index}>
            {headers.map((_, column) => <td key={column}>{row[column] ?? ''}</td>)}
          </tr>)}</tbody>
        </table>
      </div>
    )
  }
  const markdown = /\.md$/i.test(name)
  return <div className="document-prose forge-reveal">{text.trim().split(/\r?\n[ \t]*\r?\n/).map((block, index) => {
    const heading = markdown && /^(#{1,6})[ \t]+([^\r\n]+)/.exec(block)
    if (!heading) return <p key={index} className={block === citedParagraph ? 'cited-paragraph' : undefined}>{block}</p>
    const title = heading[2].trim()
    const body = block.slice(heading[0].length).trim()
    return <div key={index}><h3>{title}</h3>{body && <p>{body}</p>}</div>
  })}</div>
}

export function CopyText({ text, label }) {
  const [status, setStatus] = useState('')
  return <>
    <Button type="button" variant="ghost" size="icon-sm" title={label} aria-label={label} onClick={async () => {
      try {
        await navigator.clipboard.writeText(text)
        setStatus('Copied.')
      } catch {
        setStatus('Clipboard access is unavailable. You can select and copy the text.')
      }
    }}><Copy aria-hidden="true" /></Button>
    <span className="reader-copy-status" role="status">{status}</span>
  </>
}

function excerptFrom(preview, markdown) {
  if (!preview?.text.trim()) return null
  const blocks = preview.text.trim().split(/\r?\n[ \t]*\r?\n/)
  let locator = preview.location
  for (const block of blocks) {
    const heading = markdown && /^#{1,6}[ \t]+([^\r\n]+)/.exec(block)
    const body = heading ? block.slice(heading[0].length).trim() : block
    if (heading) locator = heading[1].trim()
    if (!body) continue
    const excerpt = body.length > 480 ? `${body.slice(0, 480).replace(/\s+\S*$/, '')}…` : body
    return { locator, excerpt }
  }
  return null
}

export function useSourcePreview(id, load) {
  const [attempt, setAttempt] = useState(0)
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!id || !load) return
    const controller = new AbortController()
    setError('')
    load(id, controller.signal).then(
      (response) => { if (!controller.signal.aborted) setPreview(response) },
      (failure) => { if (!controller.signal.aborted) setError(failure.message) },
    )
    return () => controller.abort()
  }, [id, load, attempt])
  return { preview, error, retry: () => setAttempt(value => value + 1) }
}

export function ReaderContent({ source, citation, load, initialView, backLabel }) {
  const resize = useSheetResize()
  const name = source.path || citation?.name
  const format = sourceFormat(source)
  const canLoad = Boolean(source.id && load)
  const markdown = format === 'Markdown'
  const [expanded, setExpanded] = useState(canLoad && initialView === 'document')
  const { preview, error, retry } = useSourcePreview(source.id, load)

  const title = (markdown && /^#[ \t]+([^\r\n]+)/.exec(preview?.text.trimStart() ?? '')?.[1]) || name
  const passage = citation?.excerpt ? citation : format !== 'CSV' ? excerptFrom(preview, markdown) : null
  const showDocument = canLoad && (expanded || !passage)
  const copyContent = showDocument ? preview?.text : passage?.excerpt
  const documentLabel = preview?.truncated === false ? 'Read full document' : 'Read document preview'

  return <>
    {backLabel && <div className="reader-back">
      <DialogClose asChild>
        <Button type="button" variant="ghost" size="sm"><ArrowLeft aria-hidden="true" />{backLabel}</Button>
      </DialogClose>
    </div>}
    <header className="reader-identity">
      <span className="detail-row-icon"><FileText size={21} aria-hidden="true" /></span>
      <div><h3>{name}</h3>{title !== name && <p>{title}</p>}</div>
    </header>
    {showDocument && error ? <div role="alert">
      <p>{error}</p>
      <Button type="button" size="sm" variant="outline" onClick={retry}>Retry preview</Button>
    </div> : showDocument && !preview ? <DocumentSkeleton label="Opening the source…" /> :
      <article key={showDocument ? 'document' : 'excerpt'} className="reader-passage forge-reveal">
        {showDocument ? <>
          {preview.truncated && <p className="reader-location">{preview.location} · Partial preview</p>}
          {preview.text ? <DocumentText name={name} text={preview.text} />
            : <p>No extractable text was found in this part of the file.</p>}
        </> : passage ? <>
          <h3>{passage.locator || 'Cited passage'}</h3>
          <blockquote>{markdown ? <DocumentText name={name} text={passage.excerpt} /> : passage.excerpt}</blockquote>
        </> : <p>This document has no preview.</p>}
      </article>}
    <footer className="reader-actions">
      <span>{format}</span>
      {copyContent && <CopyText key={showDocument ? 'document' : 'excerpt'} text={copyContent}
        label={showDocument ? 'Copy document text' : 'Copy excerpt'} />}
      {passage && canLoad && <Button type="button" variant="outline" aria-expanded={showDocument}
        onClick={event => {
          resize(event.currentTarget)
          event.currentTarget.closest('.detail-contents').scrollTop = 0
          setExpanded(!showDocument)
        }}>
        <BookOpen aria-hidden="true" />{showDocument ? 'Show excerpt' : documentLabel}<ChevronDown aria-hidden="true" />
      </Button>}
    </footer>
  </>
}

export function SourceReader({ source, sources = [], citation, load, initialView = null, backLabel, children }) {
  const files = sources.some(item => item.id === source.id) ? sources : [source]
  const sections = files.map((file, i) => ({
    id: file.id, label: file.path || citation?.name, icon: FileText, group: i === 0 ? 'Documents' : null,
    content: <ReaderContent source={file} load={load} backLabel={backLabel}
      citation={file.id === source.id ? citation : null} initialView={file.id === source.id ? initialView : null} />,
  }))
  return <WorkspaceDetailPanel title="Document preview" description={source.path || citation?.name}
    trigger={children} sections={sections} initialId={source.id} compact />
}
