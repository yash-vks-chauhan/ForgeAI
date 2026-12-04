import { CircleAlert, RotateCw } from 'lucide-react'

export function RecoveryNotice({ title, detail, reconnecting, children }) {
  const Icon = reconnecting ? RotateCw : CircleAlert
  return (
    <div className="recovery-notice motion-enter">
      <span className="upload-state-icon"><Icon aria-hidden="true" /></span>
      <div>
        <p role="status"><strong>{title}</strong></p>
        {detail && <p>{detail}</p>}
        {children && <div className="recovery-actions">{children}</div>}
      </div>
    </div>
  )
}
