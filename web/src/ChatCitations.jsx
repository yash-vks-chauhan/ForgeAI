import { useId, useLayoutEffect, useRef, useState } from 'react'
import { ArrowLeft, BookOpen, ChevronDown, Files, FileText, Wrench, X } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { CopyText, DocumentText, useSourcePreview } from './IndexedPreview.jsx'
import { DocumentSkeleton } from './LoadingSkeleton.jsx'
import { citedPassage } from './chat-answer.js'

const reducedMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches

function SourceButton({ item, selected, panel, onSelect }) {
  const Icon = item.tool ? Wrench : FileText
  return <Button type="button" variant="ghost" size="sm" className="citation-trigger"
    aria-label={`View ${item.tool ? 'result from' : 'excerpt from'} ${item.name}`} title={item.name}
    aria-controls={panel} aria-expanded={panel ? selected : undefined} aria-pressed={panel ? undefined : selected}
    onClick={event => onSelect(item, event.currentTarget)}>
    <Icon aria-hidden="true" /><span>{item.name}</span>
  </Button>
}

function Passage({ source, passage }) {
  const { heading, body, start, phrase } = passage
  return <div className="chat-passage-text" aria-live="polite">
    {heading && <h3>{heading}</h3>}
    {body ? <blockquote className="chat-source-excerpt">
      {phrase ? <>{body.slice(0, start)}<mark>{phrase}</mark>{body.slice(start + phrase.length)}</>
        : /\.md$/i.test(source.name) && /^#{1,6}\s/m.test(body) ? <DocumentText name={source.name} text={body} /> : body}
    </blockquote> : <p>No excerpt was saved for this source.</p>}
    {source.excerpt_truncated && <small>The source continues beyond this preview.</small>}
  </div>
}

function CitationContent({ item, grouped, question, answer, loadPreview, close, selection, onChange }) {
  const [reading, setReading] = useState(false)
  const { index, fullExcerpt } = selection
  const { file, passages, name } = item
  const source = passages[index]
  const passage = citedPassage(source, answer, question)
  const { preview, error, retry } = useSourcePreview(file?.id, loadPreview)
  const readButton = useRef(null)
  const backButton = useRef(null)
  const scrollPosition = useRef(null)

  useLayoutEffect(() => {
    if (scrollPosition.current === null) return
    const target = reading ? backButton.current : readButton.current
    const flow = target.closest('.chat-flow')
    if (reading) {
      flow.scrollTop += target.getBoundingClientRect().top - flow.getBoundingClientRect().top - 18
    } else {
      flow.scrollTop = scrollPosition.current
      scrollPosition.current = null
    }
    target.focus({ preventScroll: true })
  }, [reading])

  if (reading) {
    const body = passage.body
    const text = preview?.text
    const pageMatches = !/\.pdf$/i.test(name) || source.locator?.split(',')[0].toLowerCase() === preview?.location?.toLowerCase()
    const unique = body && text?.includes(body) && text.indexOf(body) === text.lastIndexOf(body)
    return <section className="chat-document" aria-label={name} onKeyDown={event => {
      if (event.key === 'Escape') { event.stopPropagation(); setReading(false) }
    }}>
      <Button type="button" size="sm" variant="ghost" ref={backButton} onClick={() => setReading(false)}>
        <ArrowLeft aria-hidden="true" />Back to answer
      </Button>
      {error ? <div role="alert"><p>{error}</p>
        <Button type="button" size="sm" variant="outline" onClick={retry}>Retry preview</Button>
      </div> : !preview ? <DocumentSkeleton label="Opening the source…" /> : <>
        {preview.truncated && <p className="reader-location">{preview.location} · Partial preview</p>}
        {text ? <DocumentText name={name} text={text} citedParagraph={pageMatches && unique ? body : null} />
          : <p>No extractable text was found in this part of the file.</p>}
        {text && <CopyText text={text} label="Copy document text" />}
      </>}
    </section>
  }

  const locator = source.locator?.replace(/^words (\d+)-(\d+)$/, 'Words $1–$2')
  const canRead = Boolean(file?.id && loadPreview)
  const shortened = passage.body !== source.excerpt && Boolean(source.excerpt)
  return <>
    <div className="chat-source-meta">
      <span>{grouped ? 'Cited passage' : name}{locator && ` · ${locator}`}</span>
      {passages.length > 1 && <select aria-label="Cited passage" value={index} onChange={event => {
        onChange({ index: Number(event.target.value), fullExcerpt: false })
      }}>
        {passages.map((part, i) => <option key={part.id} value={i}>{i + 1} of {passages.length}</option>)}
      </select>}
      <Button type="button" size="icon-sm" variant="ghost" aria-label="Close source preview" onClick={close}>
        <X aria-hidden="true" />
      </Button>
    </div>
    <Passage key={source.id} source={source} passage={fullExcerpt ? { body: source.excerpt } : passage} />
    <div className="chat-source-footer">
      {canRead && <Button ref={readButton} type="button" size="sm" variant="outline" className="chat-open-document"
        onClick={event => {
          scrollPosition.current = event.currentTarget.closest('.chat-flow').scrollTop
          setReading(true)
        }}>
        <BookOpen aria-hidden="true" />{preview?.truncated === false ? 'Read full document' : 'Read document preview'}
      </Button>}
      {shortened && (fullExcerpt || !canRead || error || (preview && !preview.text?.includes(source.excerpt))) &&
        <Button type="button" variant="ghost" size="sm" aria-expanded={fullExcerpt}
          onClick={() => onChange({ fullExcerpt: !fullExcerpt })}>
          {fullExcerpt ? 'Show less' : 'Show full excerpt'}
        </Button>}
      {source.excerpt && <CopyText key={source.id} text={source.excerpt} label="Copy excerpt" />}
    </div>
  </>
}

export function ChatCitations({ files, tools, question, answer, loadPreview, children }) {
  const panel = useId()
  const group = files.length > 2
  const [selection, setSelection] = useState(null)
  const [open, setOpen] = useState(false)
  const current = [...files, ...tools].find(item => item.key === selection?.key)
  const grouped = group && !current?.tool
  const root = useRef(null)
  const opener = useRef(null)
  const previousHeight = useRef(null)
  function changeSelection(changes) {
    if (open) previousHeight.current = root.current.getBoundingClientRect().height
    setSelection(previous => ({ ...previous, ...changes }))
  }

  useLayoutEffect(() => {
    const element = root.current
    const previous = previousHeight.current
    previousHeight.current = null
    if (!open || !element) return
    const flow = element.closest('.chat-flow')
    const start = flow.scrollTop
    const active = element.querySelector('.citation-trigger[aria-pressed=true]')
    if (active) {
      const row = active.parentElement
      const delta = active.getBoundingClientRect().left - row.getBoundingClientRect().left
      const right = delta + active.offsetWidth - row.clientWidth
      if (delta < 0 || right > 0) row.scrollBy({ left: delta < 0 ? delta : right, behavior: reducedMotion() ? 'instant' : 'smooth' })
    }
    const next = element.offsetHeight
    let resize
    if (previous && previous !== next && !reducedMotion()) {
      resize = element.animate([{ height: previous + 'px', overflow: 'clip' }, { height: next + 'px', overflow: 'clip' }],
        { duration: 200, easing: 'cubic-bezier(.2,.7,.22,1)' })
    }
    let cancelled = false
    const opening = element.getAnimations({ subtree: true }).map(animation => animation.finished)
    Promise.allSettled(opening).then(() => {
      if (cancelled || !element.isConnected || flow.scrollTop !== start) return
      const bounds = flow.getBoundingClientRect()
      const rect = element.getBoundingClientRect()
      const distance = Math.min(rect.top - bounds.top - 16, rect.bottom - bounds.bottom + 12)
      if (distance > 0) flow.scrollBy({ top: distance, behavior: reducedMotion() ? 'instant' : 'smooth' })
    })
    return () => {
      cancelled = true
      resize?.cancel()
    }
  }, [selection, open])

  function close() {
    setOpen(false)
    opener.current?.focus({ preventScroll: true })
  }

  function select(item, button) {
    if (open && button === opener.current) return close()
    if (button) opener.current = button
    if (item !== current) changeSelection({ key: item.key, index: 0, fullExcerpt: false })
    setOpen(true)
  }

  const fileButtons = files.map(item => <SourceButton key={item.key} item={item} selected={open && item === current}
    panel={group ? undefined : panel} onSelect={group ? item => select(item) : select} />)
  return <div className="chat-citations" ref={root} onKeyDown={event => {
    if (event.key === 'Escape' && open) { event.stopPropagation(); close() }
  }}>
    <div className="chat-source-bar">
      <div className="chat-source-files" role="group" aria-label="Cited sources">
        {group ? <Button type="button" variant="ghost" size="sm" className="citation-trigger"
          aria-controls={panel} aria-expanded={open && grouped}
          onClick={event => select(grouped && current ? current : files[0], event.currentTarget)}>
          <Files aria-hidden="true" />{files.length} sources<ChevronDown className="chat-source-caret" aria-hidden="true" />
        </Button> : fileButtons}
        {tools.map(item => <SourceButton key={item.key} item={item} selected={open && current === item}
          panel={panel} onSelect={select} />)}
      </div>
      {children}
    </div>
    <div className="chat-source-drawer" id={panel} aria-hidden={!open} inert={!open}>
      <div className="chat-source-clip">
        {current && <section className="chat-passage" aria-label="Source preview">
          {grouped && <div className="chat-source-files" role="group" aria-label="Choose a source">{fileButtons}</div>}
          <CitationContent key={current.key} item={current} grouped={grouped} question={question} answer={answer}
            loadPreview={loadPreview} close={close} selection={selection} onChange={changeSelection} />
        </section>}
      </div>
    </div>
  </div>
}
