export const SUGGESTION_SLOTS = 3

export function selectSuggestions(questions, transcript) {
  const lastAsked = new Map()
  transcript.forEach(({ question, suggestedQuestion }, index) => {
    lastAsked.set(question, index)
    if (suggestedQuestion) lastAsked.set(suggestedQuestion, index)
  })
  const unused = questions.filter(({ question }) => !lastAsked.has(question))
  const used = questions.filter(({ question }) => lastAsked.has(question))
    .sort((first, second) => lastAsked.get(first.question) - lastAsked.get(second.question))
  return {
    visible: [...unused, ...used].slice(0, SUGGESTION_SLOTS),
    used: used.map(({ question }) => question),
    unusedCount: unused.length,
  }
}
