export const maxBriefLength = 4_000
export const maxSourceFiles = 12
export const maxSourceBytes = 5 * 1024 * 1024
export const maxUploadBytes = 12 * 1024 * 1024
export const acceptedSourceFiles = '.pdf,.txt,.md,.csv,.json'

const sourcePolicyName = 'forgeai-sources.json'
const sourceExtensions = new Set(['.pdf', '.txt', '.md', '.csv'])
const byteLength = (text) => new TextEncoder().encode(text).length

function validSourceName(name) {
  const extensionStart = name.lastIndexOf('.')
  return Boolean(name) && byteLength(name) <= 200 &&
    !/[\\/\p{C}\p{Z}]/u.test(name.replaceAll(' ', '')) &&
    (name === sourcePolicyName || (extensionStart > 0 &&
      sourceExtensions.has(name.slice(extensionStart).toLowerCase())))
}

export function uploadSizeError(files, brief) {
  // The server also counts the multipart framing around these inputs.
  const inputSize = files.reduce((size, file) => size + file.size, byteLength(brief.trim()))
  return inputSize >= maxUploadBytes ? 'The full upload must fit within 12 MB. Remove or shrink a source file.' : null
}

export function validateSourceSelection(existing, incoming, brief) {
  const combined = [...existing, ...incoming]
  if (combined.length > maxSourceFiles) return [`Choose up to ${maxSourceFiles} files in total.`]

  const seenNames = new Set(existing.map(({ name }) => name.toLowerCase()))
  const errors = []
  for (const file of incoming) {
    const name = file.name.toLowerCase()
    if (!validSourceName(file.name)) {
      errors.push(`${file.name}: use a plain PDF, TXT, MD, CSV, or ${sourcePolicyName} filename.`)
    } else if (seenNames.has(name)) {
      errors.push(`${file.name}: every source needs a distinct filename.`)
    } else if (!file.size) {
      errors.push(`${file.name}: this file is empty.`)
    } else if (file.size > maxSourceBytes) {
      errors.push(`${file.name}: each source must be 5 MB or smaller.`)
    }
    seenNames.add(name)
  }

  const sizeError = uploadSizeError(combined, brief)
  if (sizeError) errors.push(sizeError)
  return errors
}

export function sourceSizeLabel(bytes) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${Number((bytes / 1024).toFixed(1))} KB`
  return `${Number((bytes / (1024 * 1024)).toFixed(1))} MB`
}
