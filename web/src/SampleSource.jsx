import { SourceReader } from './IndexedPreview.jsx'
import borrowing from '../../examples/library/docs/borrowing.md?raw'
import purchasing from '../../examples/ship-spares/docs/purchasing-policy.md?raw'
import catalogueR1 from '../../examples/ship-spares/docs/saltmere-r1.csv?raw'
import catalogueR2 from '../../examples/ship-spares/docs/saltmere-r2.csv?raw'

const documents = {
  'borrowing.md': borrowing,
  'purchasing-policy.md': purchasing,
  'saltmere-r1.csv': catalogueR1,
  'saltmere-r2.csv': catalogueR2,
}

async function loadSampleDocument(path) {
  const text = documents[path]
  if (!text) throw new Error('The document is unavailable in the sample.')
  return { text, truncated: false }
}

export function CitedSource({ item, children }) {
  const source = { id: item.file, path: item.file }
  const citation = { locator: item.location, excerpt: item.excerpt }
  return <SourceReader source={source} citation={citation} load={loadSampleDocument} initialView="excerpt">
    {children}
  </SourceReader>
}
