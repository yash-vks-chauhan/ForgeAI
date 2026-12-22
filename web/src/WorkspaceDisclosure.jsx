import { ChevronDown } from 'lucide-react'

// Native details also lets review links reveal a specific case inside a closed row.
export function WorkspaceDisclosure({ icon: Icon, label, meta, className = '', children, ...props }) {
  return (
    <details className={`workspace-disclosure-row ${className}`} {...props}>
      <summary>
        <Icon size={16} aria-hidden="true" />
        <strong>{label}</strong>
        {meta != null && <span>{meta}</span>}
        <ChevronDown size={15} aria-hidden="true" />
      </summary>
      {children}
    </details>
  )
}
