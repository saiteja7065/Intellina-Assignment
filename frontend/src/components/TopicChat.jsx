import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'

// Grounded "Explain this topic" side panel. Every answer comes from the
// Step 4 RAG pipeline: retrieval over the student's own study material,
// then generation from those chunks only, with sources.
export default function TopicChat({ open, topic, onTopicChange, onClose }) {
  const [topics, setTopics] = useState([])
  const [messages, setMessages] = useState([]) // {role, content, sources?, covered?}
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const endRef = useRef(null)
  const inputRef = useRef(null)

  useEffect(() => {
    if (!open) return
    let active = true
    api('/topics')
      .then((m) => active && setTopics(m.topics.map((t) => t.name)))
      .catch(() => {})
    inputRef.current?.focus()
    return () => {
      active = false
    }
  }, [open])

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, busy])

  async function send(text) {
    const question = text.trim()
    if (!question || busy) return
    // Error notices (e.g. API limit) are not part of the conversation.
    const history = messages.filter((m) => !m.error).map(({ role, content }) => ({ role, content }))
    setMessages((m) => [...m, { role: 'user', content: question }])
    setInput('')
    setBusy(true)
    try {
      const r = await api('/rag/answer', { method: 'POST', body: { question, topic, history } })
      setMessages((m) => [...m, { role: 'assistant', content: r.answer, sources: r.sources, covered: r.covered }])
    } catch (err) {
      setMessages((m) => [...m, { role: 'assistant', content: err.message, error: true }])
    } finally {
      setBusy(false)
    }
  }

  if (!open) return null

  const starters = topic
    ? [`Explain ${topic} simply`, `What are the key points of ${topic}?`, `What do students usually mix up in ${topic}?`]
    : []

  return (
    <aside
      className="fixed inset-y-0 right-0 z-40 flex w-full max-w-md flex-col border-l border-rule bg-paper shadow-[-12px_0_32px_-16px_rgba(29,36,51,0.25)]"
      aria-label="Explain a topic"
    >
      <div className="border-b border-rule px-5 py-4">
        <div className="flex items-center justify-between">
          <h2 className="text-h3">Explain a topic</h2>
          <button onClick={onClose} className="link text-sm">
            Close
          </button>
        </div>
        <p className="mt-1 text-sm text-ink-soft">Answers use only your own notes, and show the page they came from.</p>
        <div className="mt-3 flex items-center gap-3">
          <label className="sr-only" htmlFor="chat-topic">
            Topic
          </label>
          <select
            id="chat-topic"
            value={topic}
            onChange={(e) => onTopicChange(e.target.value)}
            className="field flex-1 py-1.5 text-sm"
          >
            <option value="">Any topic</option>
            {topics.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
          {messages.length > 0 && (
            <button onClick={() => setMessages([])} className="link text-sm">
              Start over
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 space-y-5 overflow-y-auto px-5 py-5" aria-live="polite">
        {messages.length === 0 &&
          (topic ? (
            <div className="space-y-2">
              <p className="text-sm text-ink-soft">Try one of these, or ask your own question below.</p>
              {starters.map((s) => (
                <button
                  key={s}
                  onClick={() => send(s)}
                  className="block w-full rounded-md border-[1.5px] border-rule bg-sheet px-3 py-2 text-left text-sm hover:border-biro hover:text-biro"
                >
                  {s}
                </button>
              ))}
            </div>
          ) : (
            <p className="text-sm text-ink-soft">Choose a topic above, or ask anything about your notes.</p>
          ))}

        {messages.map((m, i) => (
          <Message key={i} m={m} />
        ))}
        {busy && <p className="text-sm text-ink-faint">Looking through your notes…</p>}
        <div ref={endRef} />
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault()
          send(input)
        }}
        className="flex gap-2 border-t border-rule bg-sheet p-3"
      >
        <label className="sr-only" htmlFor="chat-input">
          Your question
        </label>
        <input
          id="chat-input"
          ref={inputRef}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={topic ? `Ask about ${topic}` : 'Ask about your notes'}
          className="field flex-1"
        />
        <button type="submit" disabled={busy || !input.trim()} className="btn">
          Ask
        </button>
      </form>
    </aside>
  )
}

function Message({ m }) {
  if (m.role === 'user') {
    return (
      <div className="ml-10 rounded-lg rounded-br-sm bg-biro px-3.5 py-2.5 text-[0.9375rem] text-white">{m.content}</div>
    )
  }
  if (m.error) {
    return <p className="mr-6 border-l-2 border-red pl-3 text-[0.9375rem] text-red">{m.content}</p>
  }
  return (
    <div className="mr-6">
      <p className={`whitespace-pre-line text-[0.9375rem] ${m.covered === false ? 'text-ink-soft' : ''}`}>{m.content}</p>
      {m.covered === false && (
        <p className="mt-1 text-sm text-ink-faint">Add notes on this to your study material and ask again.</p>
      )}
      {m.sources?.length > 0 && (
        <div className="mt-2 space-y-1">
          {m.sources.map((s) => (
            <Source key={s.id} s={s} />
          ))}
        </div>
      )}
    </div>
  )
}

function Source({ s }) {
  const [open, setOpen] = useState(false)
  return (
    <div>
      <button onClick={() => setOpen(!open)} aria-expanded={open} className="source hover:underline">
        {s.citation} {open ? '(hide text)' : '(show text)'}
      </button>
      {open && (
        <blockquote className="mt-1 whitespace-pre-line border-l-2 border-rule pl-3 text-sm text-ink-soft">
          {s.excerpt}
        </blockquote>
      )}
    </div>
  )
}
