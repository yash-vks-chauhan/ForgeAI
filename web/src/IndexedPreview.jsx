import { useEffect, useState } from 'react'
import { Copy, FileText } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from '@/components/ui/dialog'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'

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
      <div className="document-table-scroll" tabIndex={0} aria-label="Source table">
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
  return <div className="document-prose">{text.trim().split(/\r?\n[ \t]*\r?\n/).map((block, index) => {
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

function IndexedText({ source, load }) {
  const [attempt, setAttempt] = useState(0)
  const [preview, setPreview] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    load(source.id, controller.signal).then(
      (response) => { if (!controller.signal.aborted) setPreview(response) },
      (failure) => { if (!controller.signal.aborted) setError(failure.message) },
    )
    return () => controller.abort()
  }, [source.id, load, attempt])

  if (error) return <div className="reader-body">
    <p role="alert">{error}</p>
    <Button type="button" size="sm" variant="outline" onClick={() => setAttempt((value) => value + 1)}>Retry preview</Button>
  </div>
  if (!preview) return <p className="reader-body" role="status">Opening the source…</p>

  return (
    <div className="reader-body">
      <div className="reader-toolbar">
        <p>{preview.location}{preview.truncated && ' · Partial preview'}</p>
        {preview.text && <CopyText text={preview.text} label="Copy document text" />}
      </div>
      {preview.text ? <DocumentText name={source.path} text={preview.text} />
        : <p>No extractable text was found in this part of the file.</p>}
    </div>
  )
}

export function SourceReader({ source, citation, load, children }) {
  const canLoad = Boolean(source.id && load)
  const excerpt = citation?.excerpt
  const name = source.path || citation?.name
  return (
    <Dialog>
      <DialogTrigger asChild>{children}</DialogTrigger>
      <DialogContent className="workspace-reader forge-modal">
        <DialogHeader>
          <DialogTitle><FileText size={17} aria-hidden="true" />{name}</DialogTitle>
          <DialogDescription>{citation?.locator || 'Indexed source document'}</DialogDescription>
        </DialogHeader>
        <Tabs defaultValue={canLoad ? 'document' : 'excerpt'}>
            {excerpt && canLoad && <TabsList variant="line" aria-label="Document view">
              <TabsTrigger value="excerpt">Excerpt</TabsTrigger>
              <TabsTrigger value="document">Document</TabsTrigger>
            </TabsList>}
            {excerpt && <TabsContent value="excerpt" className="reader-body">
              <div className="reader-toolbar">
                <p>{citation.locator || 'Cited passage'}</p>
                <CopyText text={excerpt} label="Copy excerpt" />
              </div>
              <blockquote>{excerpt}</blockquote>
            </TabsContent>}
            {canLoad && <TabsContent value="document"><IndexedText source={source} load={load} /></TabsContent>}
        </Tabs>
      </DialogContent>
    </Dialog>
  )
}
