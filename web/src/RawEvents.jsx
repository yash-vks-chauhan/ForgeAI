import { useEffect, useState } from 'react'
import { Check, Copy } from 'lucide-react'
import { Button } from '@/components/ui/button'

export function RawEvents({ events = [] }) {
  const [copyStatus, setCopyStatus] = useState('')
  useEffect(() => {
    if (copyStatus !== 'Copied') return
    const timer = setTimeout(() => setCopyStatus(''), 2200)
    return () => clearTimeout(timer)
  }, [copyStatus])
  async function copy() {
    try { await navigator.clipboard.writeText(events.join('\n')); setCopyStatus('Copied') }
    catch { setCopyStatus('Select the event text to copy it.') }
  }
  return <section className="raw-events">
    <div className="event-actions">
      <h3 className="detail-section-heading">Raw events</h3>
      {events.length > 0 && <Button type="button" size="sm" variant="outline" onClick={copy}>
        {copyStatus === 'Copied' ? <><Check aria-hidden="true" />Copied</> : <><Copy aria-hidden="true" />Copy events</>}
      </Button>}
    </div>
    <span role="status" className={!copyStatus || copyStatus === 'Copied' ? 'sr-only' : undefined}>{copyStatus}</span>
    {events.length > 0
      ? <ol className="event-list">{events.map((event, index) => <li key={index}>{event}</li>)}</ol>
      : <p>No raw events are available for this run.</p>}
  </section>
}
