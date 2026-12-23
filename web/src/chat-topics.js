// The saved suggestion is the question to ask. Labels and highlights are
// presentation only and must not change that question or the agent's reply.
const intents = [
  [/\b(?:late|overdue) (?:fees?|charges?|fines?|penalties)\b/i, 'Late fees', 'clock'],
  [/\b(?:overdue|late returns?|return(?:ed)?(?: .+)? late)\b/i, 'Late returns', 'clock'],
  [/\b(?:refunds?|refunded)\b/i, 'Refunds', 'tray'],
  [/\bdeposits?\b/i, 'Deposit', 'card'],
  [/\b(?:rental (?:charges?|rates?|fees?)|daily rates?)\b/i, 'Rental rates', 'card'],
  [/\bpick[ -]?up\b/i, 'Pickup', 'box'],
  [/\b(?:returns?|returned|returning)\b/i, 'Returns', 'tray'],
  [/\b(?:renew|renewals?|renewed|renewing)\b/i, 'Renewals', 'clock'],
  [/\b(?:book holds?|place a hold|reservations?)\b/i, 'Holds', 'books'],
  [/\b(?:how many|maximum|limit)\b.*\bbooks?\b|\bbook limits?\b/i, 'Book limits', 'books'],
  [/\b(?:borrowing|loan) limits?\b/i, 'Loan limits', 'books'],
  [/\b(?:opening hours|business hours|branch hours|open on|close on)\b/i, 'Hours', 'clock'],
  [/\b(?:loan period|how long .*(?:borrow|keep))\b/i, 'Loan period', 'clock'],
  [/\b(?:eligibility|eligible|qualify)\b/i, 'Eligibility', 'card'],
  [/\b(?:apply for|get|obtain|request) (?:an? )?(?:\w+ )?card\b/i, 'Card application', 'card'],
  [/\bproof of address\b/i, 'Address ID', 'card'],
  [/\b(?:activity kits?)\b/i, 'Activity kits', 'box'],
  [/\b(?:library card|membership)\b/i, 'Membership', 'card'],
]

const skip = new Set(('a an the it and or to of for on at with in from by if my me i we your you our is are be ' +
  'has have had was were do does did can could should would will must may when where who which why what ' +
  'how many much long about this that there their these those they please tell explain get use need ' +
  'one two three per once time each any some more s apply see find show list give provide under ' +
  'into not available required based according regarding information details').split(' '))

function words(text) {
  return Array.from(text.matchAll(/[\p{L}\p{N}][\p{L}\p{N}\p{M}]*(?:[-_][\p{L}\p{N}]+)*/gu), match => ({
    word: match[0], key: match[0].toLowerCase(), start: match.index, end: match.index + match[0].length,
  })).filter(({ key }) => !skip.has(key) && /\p{L}/u.test(key))
}

function compactLabel(terms) {
  const first = terms[0]?.word
  if (!first) return ''
  const label = first.charAt(0).toUpperCase() + first.slice(1)
  const next = terms[1]?.word
  return next && label.length + next.length < 16 ? label + ' ' + next : label
}

export function questionTopics(choices) {
  const terms = choices.map(({ question }) => words(question))
  const inferred = choices.map(({ question }) => intents.find(([pattern]) => pattern.test(question)))
  const labels = new Set()
  return choices.map(({ question }, index) => {
    const [, intent, kind = 'document'] = inferred[index] ?? []
    const unique = terms[index].filter(({ key }) =>
      !terms.some((list, i) => i !== index && list.some(term => term.key === key)))
    const repeated = inferred.some((match, i) => i !== index && match === inferred[index])
    const candidates = [repeated && compactLabel(unique), intent, compactLabel(terms[index]), compactLabel(unique)]
    const label = candidates.find(text => text && !labels.has(text.toLowerCase())) || 'Question ' + (index + 1)
    labels.add(label.toLowerCase())
    return { label, kind, question }
  })
}

// Use original offsets and whole phrases. A pair cannot cross punctuation,
// paragraph breaks or markdown emphasis. Never link a generic verb on its own.
const generic = new Set(['borrow', 'keep', 'card', 'adult', 'cardholder', 'book', 'cost', 'many', 'include'])
const normalize = key => key.replace(/^(renew|return)(ed|ing|als?)$/, '$1').replace(/([^s])s$/, '$1')
const durationPattern = /\b(?:\d+|one|two|three|four|five|six|seven|ten|fourteen|twenty-one) (?:calendar |business )?(?:days?|weeks?|months?)\b/i

function phrases(text) {
  const tokens = words(text)
  const hits = []
  for (const [i, token] of tokens.entries()) {
    const next = tokens[i + 1]
    const key = normalize(token.key)
    if (next && next.start === token.end + 1 && text[token.end] === ' ') {
      hits.push({ start: token.start, end: next.end, key: key + ' ' + normalize(next.key), pair: true })
    }
    if ((key.length >= 4 || key === 'kit') && !generic.has(key)) hits.push({ start: token.start, end: token.end, key })
  }
  return hits
}

export function topicLinks(text, topics) {
  if (!topics.length) return []
  const options = topics.map(({ label, question }) => ({
    name: label.toLowerCase().split(' ').map(normalize).join(' '),
    keys: new Set(phrases(question).map(term => term.key)),
    question,
  }))
  const matches = []
  for (const { start, end, key, pair } of phrases(text)) {
    if (end - start > 32) continue
    const related = options.filter(({ keys, name }) =>
      name === key || keys.has(key) || (key === 'activity kit' && keys.has('kit')))
    for (const { question, name } of related) {
      if (!pair && related.length > 1 && name !== key) continue
      const score = name === key ? 4 : pair ? 2 : 1
      matches.push({ start, end, key, question, score })
    }
  }
  // Only connect a duration to a late-return question if the same sentence
  // already mentions the item in that question.
  for (const { name, question } of options) {
    if (name !== 'late fee' && name !== 'late return') continue
    const subject = matches.find(hit => hit.question === question && hit.score === 2)
    if (!subject) continue
    const sentence = text.slice(subject.end, subject.end + 100).split(/[.!?\n]/)[0]
    const duration = sentence.match(durationPattern)
    if (!duration) continue
    const start = subject.end + duration.index
    matches.push({ start, end: start + duration[0].length, key: 'duration', question, score: 3 })
  }
  const links = []
  for (const hit of matches.sort((a, b) => b.score - a.score)) {
    if (links.some(link => link.question === hit.question || link.key === hit.key ||
      (link.start < hit.end && hit.start < link.end))) continue
    links.push(hit)
    if (links.length === topics.length) break
  }
  return links.sort((a, b) => a.start - b.start)
}
