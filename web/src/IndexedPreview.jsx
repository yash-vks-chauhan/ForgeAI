import { useEffect, useState } from 'react'
import { Button } from '@/components/ui/button'

export function IndexedPreview({ source, load }) {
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

  if (error) return <div className="build-source-preview">
    <p role="alert">{error}</p>
    <Button type="button" size="xs" variant="outline" onClick={() => setAttempt((value) => value + 1)}>Retry preview</Button>
  </div>
  if (!preview) return <div className="build-source-preview"><p role="status">Opening the source…</p></div>
  return (
    <div className="build-source-preview indexed-preview">
      <p><strong>{preview.location}</strong>{preview.truncated && <span> · Excerpt</span>}</p>
      {preview.text ? <pre tabIndex={0}>{preview.text}</pre> : <p>No extractable text was found in this part of the file.</p>}
    </div>
  )
}
