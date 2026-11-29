import { BookOpen, FileText, Wrench } from 'lucide-react'
import libraryBrief from '../../examples/library/brief.md?raw'
import rentalBrief from '../../examples/rental/brief.md?raw'
import { agentTitle } from './workspace-session.js'

const library = { title: 'Paperbridge Library', subtitle: 'Library policy assistant', Icon: BookOpen }
const rental = { title: 'Fieldspan Equipment', subtitle: 'Equipment rental assistant', Icon: Wrench }
const exampleIdentities = new Map([
  [agentTitle(libraryBrief), library],
  [library.title, library],
  [agentTitle(rentalBrief), rental],
  [rental.title, rental],
])

export function agentIdentity(title) {
  return exampleIdentities.get(title) ?? { title, subtitle: 'Document assistant', Icon: FileText }
}
