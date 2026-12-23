import { CircleAlert } from 'lucide-react'
import { Progress } from '@/components/ui/progress'

export function UploadStatus({ upload, fileCount }) {
  if (!upload) return null
  if (upload.phase === 'failed') {
    return <div className="upload-state upload-failure motion-enter" role="alert" data-phase="failed">
      <CircleAlert size={16} aria-hidden="true" /><p>{upload.error}</p>
    </div>
  }
  const starting = upload.phase === 'starting'
  const progress = !starting && Number.isFinite(upload.progress) ? upload.progress : null
  const title = starting ? 'Files sent. Starting your build…'
    : fileCount ? `Uploading ${fileCount} ${fileCount === 1 ? 'file' : 'files'}…` : 'Sending source files…'
  return (
    <div className="upload-state motion-enter" data-phase={upload.phase}>
      <div className="upload-label">
        <strong role="status">{title}</strong>
        {progress != null && <span aria-hidden="true">{progress}%</span>}
      </div>
      <Progress value={progress} aria-label={starting ? 'Starting your build' : 'Source upload progress'} />
    </div>
  )
}
