import { CircleAlert, CloudUpload, FileCheck2 } from 'lucide-react'
import { Progress } from '@/components/ui/progress'
import { SkeletonBlock } from './LoadingSkeleton.jsx'

export function UploadStatus({ upload }) {
  if (!upload) return null
  const failed = upload.phase === 'failed'
  const sent = upload.phase === 'starting'
  const Icon = failed ? CircleAlert : sent ? FileCheck2 : CloudUpload
  const title = failed ? 'Couldn’t start the build' : sent ? 'Waiting for ForgeAI to start' : 'Sending source files'
  return (
    <div className="upload-state motion-enter" data-phase={upload.phase}>
      <span className="upload-state-icon"><Icon aria-hidden="true" /></span>
      <div>
        <p role={failed ? 'alert' : 'status'}><strong key={title} className="motion-enter">{title}</strong></p>
        <p>{failed ? upload.error : sent ? 'The upload was sent. ForgeAI is confirming your run.' : 'Keep this page open while your files are sent.'}</p>
        {!failed && (sent || upload.progress == null
          ? <SkeletonBlock className="source-upload-skeleton" height="3px" radius="999px" />
          : <Progress value={upload.progress} aria-label="Source upload progress" />)}
      </div>
    </div>
  )
}
