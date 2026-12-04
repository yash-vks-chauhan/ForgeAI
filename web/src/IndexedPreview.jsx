import { useEffect, useState } from 'react'
import { ArrowLeft, Copy, FileText } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogClose, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { MotionTabs } from './MotionTabs.jsx'
import { Tabs, TabsContent, TabsTrigger } from '@/components/ui/tabs'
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

function DocumentText({ name, text }) {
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
    if (!heading) return <p key={index}>{block}</p>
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

function ReaderContent({ source, citation, load, initialView, backLabel }) {
  const name = source.path || citation?.name
  const format = sourceFormat(source)
  const canLoad = Boolean(source.id && load)
  const markdown = format === 'Markdown'
  const [view, setView] = useState(canLoad ? initialView : null)
  const [attempt, setAttempt] = useState(0)
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!canLoad) return
    const controller = new AbortController()
    setError('')
    load(source.id, controller.signal).then(
      (response) => { if (!controller.signal.aborted) setPreview(response) },
      (failure) => { if (!controller.signal.aborted) setError(failure.message) },
    )
    return () => controller.abort()
  }, [canLoad, source.id, load, attempt])

  const title = (markdown && /^#[ \t]+([^\r\n]+)/.exec(preview?.text.trimStart() ?? '')?.[1]) || name
  const passage = citation?.excerpt ? citation : format !== 'CSV' ? excerptFrom(preview, markdown) : null
  const activeView = view ?? (passage ? 'excerpt' : 'document')
  const copyContent = activeView === 'excerpt' ? passage?.excerpt : preview?.text
  const documentLabel = preview?.truncated === false ? 'Full document' : 'Document preview'

  return (
    <>
      <DialogHeader className="reader-identity">
        <span className="reader-file-icon"><FileText size={18} aria-hidden="true" /></span>
        <div>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{title !== name ? `${name} · ` : ''}{format}</DialogDescription>
        </div>
      </DialogHeader>
      <Tabs value={activeView} onValueChange={setView} className="document-reader-tabs">
        {backLabel && <div className="reader-back">
          <DialogClose asChild>
            <Button type="button" variant="ghost" size="sm"><ArrowLeft aria-hidden="true" />{backLabel}</Button>
          </DialogClose>
        </div>}
        <div className="reader-bar">
          <MotionTabs aria-label="Document view">
            {passage && <TabsTrigger value="excerpt">Excerpt</TabsTrigger>}
            {canLoad && <TabsTrigger value="document">{documentLabel}</TabsTrigger>}
          </MotionTabs>
          {copyContent && <CopyText key={activeView} text={copyContent} label={activeView === 'excerpt' ? 'Copy excerpt' : 'Copy document text'} />}
        </div>
        {passage && <TabsContent value="excerpt" className="reader-body">
          <div className="reader-passage forge-reveal">
            <h3>{passage.locator || 'Cited passage'}</h3>
            <blockquote>{passage.excerpt}</blockquote>
          </div>
        </TabsContent>}
        {canLoad && <TabsContent value="document" className="reader-body">
          {error ? <>
            <p role="alert">{error}</p>
            <Button type="button" size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>Retry preview</Button>
          </> : preview ? <>
            {preview.truncated && <p className="reader-location">{preview.location} · Partial preview</p>}
            {preview.text ? <DocumentText name={name} text={preview.text} />
              : <p>No extractable text was found in this part of the file.</p>}
          </> : <DocumentSkeleton label="Opening the source…" />}
        </TabsContent>}
      </Tabs>
    </>
  )
}

export function SourceReader({ source, citation, load, initialView = null, backLabel, children }) {
  return (
    <Dialog>
      <DialogTrigger asChild>{children}</DialogTrigger>
      <DialogContent className="workspace-reader forge-modal">
        <ReaderContent source={source} citation={citation} load={load} initialView={initialView} backLabel={backLabel} />
      </DialogContent>
    </Dialog>
  )
}
