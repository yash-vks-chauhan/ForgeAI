export function sourceLabel({ name, locator }) {
  return locator ? `${name}, ${locator}` : name
}

// Each reference identifies a passage. The chat controls represent files.
export function chatSources(citations, sources) {
  const files = new Map()
  const tools = []
  for (const citation of citations) {
    const { name, id } = citation
    if (id?.startsWith('tool:') || citation.locator === 'Tool result') {
      tools.push({ key: id, name, tool: true, passages: [citation] })
      continue
    }
    if (!files.has(name)) {
      const file = sources.find(source => source.path === name)
      files.set(name, { key: name, name, file, passages: [] })
    }
    files.get(name).passages.push(citation)
  }
  return { files: [...files.values()], tools }
}

// Only emphasize wording that actually occurs in this citation. Keep the
// original excerpt intact for copying, including line breaks and indentation.
export function citedPassage(source, answer, question = '') {
  const { excerpt = '', name } = source
  const phrases = [...answer.matchAll(/\*\*([^*\n]+)\*\*/g)].map(match => match[1].trim()).filter(Boolean)
  const pairs = text => {
    const words = text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []
    return new Set(words.slice(1).map((word, i) => words[i] + ' ' + word))
  }
  const terms = pairs(answer)
  const asked = pairs(question)
  const markdown = /\.md$/i.test(name)
  let heading = ''
  let best
  for (const block of excerpt.split(/\r?\n[ \t]*\r?\n/)) {
    const title = markdown && /^#{1,6}[ \t]+([^\r\n]+)/.exec(block)
    if (title) heading = title[1].trim()
    const body = title ? block.slice(title[0].length).trim() : block
    if (!body.trim()) continue

    // Match complete terms only (e.g. 7 must not match 17). Prefer the
    // paragraph sharing more of the answer when a loan period occurs twice.
    const phrase = phrases.find(value => {
      const start = body.indexOf(value)
      if (start < 0) return false
      const before = body[start - 1] ?? ''
      const after = body[start + value.length] ?? ''
      return !/[\p{L}\p{N}]/u.test(before + after)
    })
    const distinct = [...pairs(body)]
    const overlap = set => distinct.filter(word => set.has(word)).length
    // Prefer phrases in the question ("Adult card") to examples in the reply.
    const score = overlap(asked) * (terms.size + 1) + overlap(terms)
    if (!best || (phrase && !best.phrase) || (Boolean(phrase) === Boolean(best.phrase) && score > best.score)) {
      best = { score, body, heading, phrase, start: phrase ? body.indexOf(phrase) : -1 }
    }
  }
  return best && (markdown || best.phrase) ? best : { body: excerpt }
}

export function answerWithSources({ text, citations }) {
  if (!citations.length) return text
  const references = citations.map((source) => `- ${sourceLabel(source)}`)
  return [text, '', 'Sources', ...references].join('\n')
}
