import { useState } from 'react'
import { ArrowRight } from 'lucide-react'
import { Popover } from 'radix-ui'
import { Button } from '@/components/ui/button'
import { TopicIcon } from './TopicIcon.jsx'
import { topicLinks } from './chat-topics.js'

export function ChatTopics({ topics, selected, onSelect }) {
  return (
    <div className="chat-topics" role="group" aria-label="Suggested questions">
      <span aria-hidden="true">Ask about</span>
      {topics.map(({ label, kind, question }) => (
        <Button key={question} type="button" variant="ghost" className="chat-topic"
          title={question} aria-label={label + ' — draft ' + question}
          aria-pressed={question === selected} onClick={() => onSelect(question === selected ? null : question)}>
          <span className="topic-art"><TopicIcon kind={kind} /></span>
          <span className="topic-label">{label}</span>
        </Button>
      ))}
    </div>
  )
}

function RelatedPhrase({ children, question, onAsk }) {
  const [trigger, setTrigger] = useState(null)
  return (
    <Popover.Root>
      <Popover.Trigger ref={setTrigger} className="chat-phrase" type="button" aria-label={children + ', show a related question'}>
        {children}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content className="chat-followup-popover" aria-label="Related question"
          side="top" sideOffset={4} collisionBoundary={trigger?.closest('.chat-flow')} collisionPadding={4} hideWhenDetached>
          <Popover.Close asChild>
            <Button type="button" variant="ghost" aria-label={'Ask ' + question}
              onClick={() => onAsk({ text: question, suggestion: question })}>
              <span>{question}</span><ArrowRight aria-hidden="true" />
            </Button>
          </Popover.Close>
          <Popover.Arrow width={14} height={7} />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  )
}

// Insert controls only inside a single formatting run. Keep newlines, emphasis
// and the text used by Copy and citations independent of suggestion state.
export function ChatReply({ text, topics, onAsk }) {
  const links = topics ? topicLinks(text, topics) : []
  const paragraphs = [[]]
  let offset = 0
  for (const [index, part] of text.split(/(\n\n+|\*\*[^*\n]+\*\*)/).entries()) {
    const start = offset
    offset += part.length
    if (part.startsWith('\n\n')) {
      paragraphs.push([])
      continue
    }
    const bold = index % 2 === 1
    const nodes = []
    let cursor = bold ? start + 2 : start
    const end = bold ? offset - 2 : offset
    for (const link of links) {
      if (link.start < cursor || link.end > end) continue
      nodes.push(text.slice(cursor, link.start), (
        <RelatedPhrase key={link.question} question={link.question} onAsk={onAsk}>
          {text.slice(link.start, link.end)}
        </RelatedPhrase>
      ))
      cursor = link.end
    }
    nodes.push(text.slice(cursor, end))
    paragraphs.at(-1).push(bold ? <strong key={start}>{nodes}</strong> : nodes)
  }
  return <div className="chat-reply">{paragraphs.map((children, i) => <p key={i}>{children}</p>)}</div>
}
