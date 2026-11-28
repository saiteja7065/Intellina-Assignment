import { useEffect, useRef, useState } from 'react'
import { api } from '../api.js'
import { PageHead, Tick } from '../components/Marks.jsx'

const CATEGORIES = [
  { type: 'Syllabus', label: 'Syllabus', hint: 'The list of topics you will be examined on. Used to build your topic map.' },
  { type: 'Study Material', label: 'Study material', hint: 'Textbook chapters and your notes. Every quiz question is written from these.' },
  { type: 'Past Papers', label: 'Past papers', hint: 'Previous exam papers. Used to see which topics come up most often.' },
]

export default function Upload() {
  const [documents, setDocuments] = useState([])
  const [loadError, setLoadError] = useState('')
  // Set when syllabus / past papers change after the topic map was built.
  const [mapStale, setMapStale] = useState(false)

  async function refresh(changedType) {
    if (changedType === 'Syllabus' || changedType === 'Past Papers') setMapStale(true)
    try {
      setDocuments(await api('/documents'))
      setLoadError('')
    } catch (err) {
      setLoadError(err.message)
    }
  }

  useEffect(() => {
    let active = true
    api('/documents')
      .then((docs) => active && setDocuments(docs))
      .catch((err) => active && setLoadError(err.message))
    return () => {
      active = false
    }
  }, [])

  return (
    <div className="space-y-12">
      <PageHead title="Your material">
        PDF or .txt files. Everything you are tested on comes only from what you upload here.
      </PageHead>

      {loadError && <p className="text-sm text-red">{loadError}</p>}

      <section aria-label="Uploaded files">
        {CATEGORIES.map((c) => (
          <CategoryRow
            key={c.type}
            category={c}
            documents={documents.filter((d) => d.doc_type === c.type)}
            onChange={() => refresh(c.type)}
          />
        ))}
      </section>

      <TopicMap
        hasSyllabus={documents.some((d) => d.doc_type === 'Syllabus')}
        hasPastPapers={documents.some((d) => d.doc_type === 'Past Papers')}
        stale={mapStale}
        onBuilt={() => setMapStale(false)}
      />
    </div>
  )
}

function CategoryRow({ category, documents, onChange }) {
  const inputRef = useRef(null)
  const [busy, setBusy] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [messages, setMessages] = useState([])

  async function handleFiles(fileList) {
    const files = Array.from(fileList || [])
    if (!files.length) return
    setBusy(true)
    const notes = []
    for (const file of files) {
      const form = new FormData()
      form.append('file', file)
      form.append('doc_type', category.type)
      try {
        const doc = await api('/documents', { method: 'POST', form })
        notes.push(
          doc.warning
            ? { kind: 'warn', text: `${file.name}: ${doc.warning}` }
            : { kind: 'ok', text: `${file.name} added, ${doc.chunk_count} passages ready to search.` },
        )
      } catch (err) {
        notes.push({ kind: 'error', text: `${file.name}: ${err.message}` })
      }
    }
    setMessages(notes)
    setBusy(false)
    if (inputRef.current) inputRef.current.value = ''
    onChange()
  }

  async function handleDelete(doc) {
    try {
      await api(`/documents/${doc.id}`, { method: 'DELETE' })
      onChange()
    } catch (err) {
      setMessages([{ kind: 'error', text: `${doc.filename}: ${err.message}` }])
    }
  }

  const color = { ok: 'text-ink-soft', warn: 'text-ink', error: 'text-red' }
  const done = documents.length > 0

  return (
    <div className="script-row border-b border-rule-soft">
      <div className="script-margin flex justify-end pt-5">{done && <Tick className="h-7 w-7" />}</div>
      <div className="script-body grid gap-4 py-5 md:grid-cols-[1fr_17rem]">
        <div className="min-w-0">
          <h2 className="text-h3">{category.label}</h2>
          <p className="mt-1 max-w-prose text-sm text-ink-soft">{category.hint}</p>

          {documents.length > 0 && (
            <ul className="mt-3 space-y-1.5">
              {documents.map((d) => (
                <li key={d.id} className="flex flex-wrap items-baseline gap-x-3 text-sm">
                  <span className="truncate font-medium" title={d.filename}>
                    {d.filename}
                  </span>
                  <span className="text-ink-faint">
                    {d.page_count > 0 ? `${d.page_count} page${d.page_count === 1 ? '' : 's'}, ` : ''}
                    {d.chunk_count} passages
                  </span>
                  <button onClick={() => handleDelete(d)} className="link text-xs" aria-label={`Remove ${d.filename}`}>
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}

          {messages.length > 0 && (
            <ul className="mt-3 space-y-1 text-sm" aria-live="polite">
              {messages.map((m, i) => (
                <li key={i} className={color[m.kind]}>
                  {m.text}
                </li>
              ))}
            </ul>
          )}
        </div>

        <label
          className={`flex min-h-24 cursor-pointer items-center justify-center rounded-lg border-[1.5px] border-dashed px-4 py-5 text-center text-sm transition-colors ${
            busy
              ? 'border-rule text-ink-faint'
              : dragging
                ? 'border-biro bg-biro-wash text-biro'
                : 'border-rule text-ink-soft hover:border-biro hover:text-biro'
          }`}
          onDragOver={(e) => {
            e.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault()
            setDragging(false)
            if (!busy) handleFiles(e.dataTransfer.files)
          }}
        >
          {busy ? 'Reading your file…' : done ? 'Add another file' : 'Choose a PDF or .txt file, or drop it here'}
          <input
            ref={inputRef}
            type="file"
            accept=".pdf,.txt"
            multiple
            disabled={busy}
            className="sr-only"
            onChange={(e) => handleFiles(e.target.files)}
          />
        </label>
      </div>
    </div>
  )
}

function TopicMap({ hasSyllabus, hasPastPapers, stale, onBuilt }) {
  const [map, setMap] = useState(null)
  const [building, setBuilding] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    api('/topics')
      .then((m) => active && setMap(m))
      .catch((err) => active && setError(err.message))
    return () => {
      active = false
    }
  }, [])

  async function build() {
    setBuilding(true)
    setError('')
    try {
      setMap(await api('/topics/build', { method: 'POST' }))
      onBuilt()
    } catch (err) {
      setError(err.message)
    } finally {
      setBuilding(false)
    }
  }

  const topics = map?.topics ?? []
  const unmatched = map?.unmatched_questions ?? []

  return (
    <section>
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-rule pb-4">
        <div className="max-w-2xl">
          <h2 className="text-h2">Topic map</h2>
          <p className="mt-1 text-ink-soft">
            The topics in your syllabus. The red number is how many past-paper questions were about that topic, so
            higher means more likely to be examined.
          </p>
        </div>
        <button onClick={build} disabled={building || !hasSyllabus} className="btn">
          {building ? 'Reading your syllabus… (20–60 s)' : topics.length ? 'Rebuild topic map' : 'Build topic map'}
        </button>
      </div>

      <div className="mt-3 space-y-1 text-sm">
        {!hasSyllabus && <p className="text-ink-soft">Add a syllabus above to build your topic map.</p>}
        {hasSyllabus && !hasPastPapers && (
          <p className="text-ink-soft">Add past papers too, so topics can be ranked by how often they are examined.</p>
        )}
        {stale && topics.length > 0 && (
          <p className="text-ink">Your syllabus or past papers changed. Rebuild the topic map to include them.</p>
        )}
        {error && <p className="text-red">{error}</p>}
        {topics.length > 0 && (
          <p className="text-ink-faint">
            {topics.length} topics, {map.total_past_questions} past-paper questions found
            {unmatched.length > 0 && `, ${unmatched.length} not about any syllabus topic`}.
          </p>
        )}
      </div>

      {topics.length > 0 && (
        <ul className="mt-2">
          {topics.map((t) => (
            <TopicRow key={t.id} topic={t} />
          ))}
        </ul>
      )}

      {unmatched.length > 0 && (
        <details className="mt-4 text-sm">
          <summary className="cursor-pointer text-ink-soft">
            Past-paper questions that don't match your syllabus ({unmatched.length})
          </summary>
          <QuestionList questions={unmatched} />
        </details>
      )}
    </section>
  )
}

function TopicRow({ topic }) {
  const [open, setOpen] = useState(false)
  const allQuestions = [...topic.past_questions, ...topic.subtopics.flatMap((s) => s.past_questions)]
  const n = topic.past_paper_frequency

  return (
    <li className="script-row border-b border-rule-soft">
      <div className="script-margin">
        <span className="mark text-2xl" aria-label={`${n} past-paper questions`}>
          ×{n}
        </span>
      </div>
      <div className="script-body">
        <button
          onClick={() => setOpen(!open)}
          aria-expanded={open}
          className="flex w-full items-baseline justify-between gap-4 text-left"
        >
          <span className="text-h3 font-bold">{topic.name}</span>
          <span className="shrink-0 text-sm text-biro">{open ? 'Hide details' : 'Show details'}</span>
        </button>
        {!open && topic.subtopics.length > 0 && (
          <p className="mt-1 text-sm text-ink-faint">{topic.subtopics.map((s) => s.name).join(', ')}</p>
        )}

        {open && (
          <div className="mt-3 space-y-3">
            {topic.subtopics.length > 0 && (
              <table className="w-full max-w-xl text-sm">
                <tbody>
                  {topic.subtopics.map((s) => (
                    <tr key={s.id} className="border-b border-rule-soft last:border-0">
                      <td className="py-1.5 pr-4">{s.name}</td>
                      <td className="py-1.5 text-right text-ink-faint">
                        {s.past_paper_frequency} past-paper question{s.past_paper_frequency === 1 ? '' : 's'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {allQuestions.length > 0 && (
              <div>
                <h3 className="text-sm font-bold">Past-paper questions on this topic</h3>
                <QuestionList questions={allQuestions} />
              </div>
            )}
          </div>
        )}
      </div>
    </li>
  )
}

function QuestionList({ questions }) {
  return (
    <ul className="mt-2 space-y-2.5">
      {questions.map((q, i) => (
        <li key={i} className="max-w-prose text-sm">
          <p>{q.text}</p>
          <p className="source mt-0.5">{q.source}</p>
        </li>
      ))}
    </ul>
  )
}
