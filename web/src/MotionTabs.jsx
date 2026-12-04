import { TabsList } from '@/components/ui/tabs'
import { useMovingIndicator } from './use-moving-indicator.js'

export function MotionTabs({ className = '', ...props }) {
  const track = useMovingIndicator('[role="tab"][aria-selected="true"]')
  return <TabsList ref={track} variant="line" className={`motion-tabs ${className}`} {...props} />
}
