export function sourceLabel({ name, locator }) {
  return locator ? `${name}, ${locator}` : name
}

export function answerWithSources({ text, citations }) {
  if (!citations.length) return text
  const references = citations.map((source) => `- ${sourceLabel(source)}`)
  return [text, '', 'Sources', ...references].join('\n')
}
