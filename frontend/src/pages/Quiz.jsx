import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { CircledScore, Fraction, PageHead, VerdictMark } from '../components/Marks.jsx'

const LETTERS = ['A', 'B', 'C', 'D']

export default function Quiz() {
  const [quiz, setQuiz] = useState(null) // unfinished quiz being taken
  const [result, setResult] = useState(null) // submitted quiz being reviewed
  const [attempts, setAttempts] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    Promise.all([api('/quiz/current'), api('/quiz/attempts')])
      .then(([current, list]) => {
        if (!active) return
        setQuiz(current)
        setAttempts(list)
      })
      .catch((err) => active && setError(err.message))
      .finally(() => active && setLoading(false))
    return () => {
      active = false
    }
  }, [])

  async function refreshAttempts() {
    try {
      setAttempts(await api('/quiz/attempts'))
    } catch {
      /* list is non-critical */
    }
  }

  async function openAttempt(id) {
    setError('')
    try {
      setResult(await api(`/quiz/${id}`))
      window.scrollTo(0, 0)
    } catch (err) {
      setError(err.message)
    }
  }

  if (loading) return <p className="text-ink-soft">Loading your quizzes…</p>

  return (
    <div className="space-y-10">
      {error && <p className="text-sm text-red">{error}</p>}

      {result ? (
        <QuizResult result={result} onClose={() => setResult(null)} />
      ) : quiz ? (
        <TakeQuiz
          quiz={quiz}
          onSubmitted={(r) => {
            setQuiz(null)
            setResult(r)
            refreshAttempts()
            window.scrollTo(0, 0)
          }}
        />
      ) : (
        <StartQuiz attempts={attempts} onStarted={setQuiz} onOpen={openAttempt} />
      )}
    </div>
  )
}

// ------------------------------------------------------------------ start --

const LENGTHS = [
  { v: 2, label: 'Quick check', hint: '2 multiple-choice questions per topic.' },
  { v: 3, label: 'Full check', hint: '3 questions per topic, including one you answer in your own words.' },
]

function StartQuiz({ attempts, onStarted, onOpen }) {
  const [perTopic, setPerTopic] = useState(3)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function start() {
    setBusy(true)
    setError('')
    try {
      onStarted(await api('/quiz/generate', { method: 'POST', body: { questions_per_topic: perTopic } }))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <PageHead title="Diagnostic quiz">
        Questions are written only from your study material, and each one shows the page it came from. Answer
        honestly: the point is to find what you don't know yet.
      </PageHead>

      <section className="space-y-5">
        <fieldset>
          <legend className="text-h3">How thorough?</legend>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            {LENGTHS.map((o) => (
              <label
                key={o.v}
                className={`flex cursor-pointer gap-3 rounded-lg border-[1.5px] p-4 ${
                  perTopic === o.v ? 'border-biro bg-biro-wash' : 'border-rule bg-sheet hover:border-ink-faint'
                }`}
              >
                <input
                  type="radio"
                  name="len"
                  className="mt-1 accent-biro"
                  checked={perTopic === o.v}
                  onChange={() => setPerTopic(o.v)}
                />
                <span>
                  <span className="block font-bold">{o.label}</span>
                  <span className="text-sm text-ink-soft">{o.hint}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>

        {error && (
          <p className="text-sm text-red" role="alert">
            {error}{' '}
            {error.includes('topic map') && (
              <Link to="/upload" className="link">
                Build it on the material page
              </Link>
            )}
          </p>
        )}

        <button onClick={start} disabled={busy} className="btn">
          {busy ? 'Writing your questions… (15–40 s)' : attempts.length ? 'Start a new quiz' : 'Start the quiz'}
        </button>
      </section>

      {attempts.length > 0 && (
        <section>
          <h2 className="border-b border-rule pb-3 text-h2">Marked quizzes</h2>
          <ul>
            {[...attempts].reverse().map((a) => (
              <li key={a.id} className="script-row border-b border-rule-soft">
                <div className="script-margin flex items-center justify-end py-2">
                  <CircledScore value={a.score_pct} size="sm" label={`Attempt ${a.attempt_number}: ${a.score_pct}%`} />
                </div>
                <div className="script-body flex flex-wrap items-center justify-between gap-3">
                  <span>
                    <span className="font-bold">Attempt {a.attempt_number}</span>
                    <span className="ml-3 text-sm text-ink-faint">
                      {new Date(a.submitted_at + 'Z').toLocaleDateString(undefined, { day: 'numeric', month: 'short' })},{' '}
                      {a.question_count} questions
                    </span>
                  </span>
                  <button onClick={() => onOpen(a.id)} className="link text-sm">
                    See the marking
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  )
}

// ------------------------------------------------------------------- take --

function groupByTopic(items) {
  const groups = []
  for (const q of items) {
    let g = groups.find((x) => x.topic === q.topic)
    if (!g) groups.push((g = { topic: q.topic, items: [] }))
    g.items.push(q)
  }
  return groups
}

function TakeQuiz({ quiz, onSubmitted }) {
  const storageKey = `quiz-${quiz.id}-answers`
  const [responses, setResponses] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(storageKey)) || {}
    } catch {
      return {}
    }
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [confirmBlank, setConfirmBlank] = useState(false)

  function setAnswer(id, value) {
    const next = { ...responses, [id]: value }
    setResponses(next)
    localStorage.setItem(storageKey, JSON.stringify(next))
  }

  const answered = quiz.questions.filter((q) => (responses[q.id] || '').trim()).length
  const unanswered = quiz.questions.length - answered

  async function submit() {
    if (unanswered > 0 && !confirmBlank) {
      setConfirmBlank(true)
      return
    }
    setBusy(true)
    setError('')
    try {
      const answers = quiz.questions.map((q) => ({ question_id: q.id, response: responses[q.id] || '' }))
      const r = await api(`/quiz/${quiz.id}/submit`, { method: 'POST', body: { answers } })
      localStorage.removeItem(storageKey)
      onSubmitted(r)
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }

  return (
    <>
      <PageHead title={`Quiz, attempt ${quiz.attempt_number}`}>
        {quiz.questions.length} questions. Your answers are saved as you go, so you can leave and come back.
      </PageHead>
      {quiz.skipped_topics.length > 0 && (
        <p className="text-sm text-ink-soft">
          Not in this quiz because your notes don't cover them yet: {quiz.skipped_topics.join(', ')}.
        </p>
      )}

      {groupByTopic(quiz.questions).map((g) => (
        <section key={g.topic}>
          <h2 className="border-b border-rule pb-2 text-h2">{g.topic}</h2>
          {g.items.map((q) => (
            <QuestionRow key={q.id} q={q} number={quiz.questions.indexOf(q) + 1}>
              {q.type === 'mcq' ? (
                <div className="mt-4 grid gap-2" role="radiogroup" aria-label={`Answer for question ${quiz.questions.indexOf(q) + 1}`}>
                  {q.options.map((opt, i) => {
                    const chosen = responses[q.id] === opt
                    return (
                      <label
                        key={opt}
                        className={`flex cursor-pointer items-start gap-3 rounded-md border-[1.5px] px-3 py-2.5 ${
                          chosen ? 'border-biro bg-biro-wash' : 'border-rule bg-sheet hover:border-ink-faint'
                        }`}
                      >
                        <input
                          type="radio"
                          name={q.id}
                          className="sr-only"
                          checked={chosen}
                          onChange={() => setAnswer(q.id, opt)}
                        />
                        <span
                          className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-full border-[1.5px] text-sm font-bold ${
                            chosen ? 'border-biro bg-biro text-white' : 'border-rule text-ink-soft'
                          }`}
                          aria-hidden
                        >
                          {LETTERS[i]}
                        </span>
                        <span className="pt-px">{opt}</span>
                      </label>
                    )
                  })}
                </div>
              ) : (
                <textarea
                  rows={3}
                  value={responses[q.id] || ''}
                  onChange={(e) => setAnswer(q.id, e.target.value)}
                  placeholder="Answer in one to three sentences"
                  aria-label={`Answer for question ${quiz.questions.indexOf(q) + 1}`}
                  className="field mt-4"
                />
              )}
            </QuestionRow>
          ))}
        </section>
      ))}

      <div className="sticky bottom-0 -mx-5 border-t border-rule bg-paper/95 px-5 py-3 backdrop-blur">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="text-sm text-ink-soft">
            {answered} of {quiz.questions.length} answered
          </span>
          <div className="flex flex-wrap items-center gap-3">
            {confirmBlank && unanswered > 0 && !busy && (
              <span className="text-sm text-ink">
                {unanswered} unanswered will be marked wrong. Hand in anyway?
              </span>
            )}
            {error && <span className="text-sm text-red">{error}</span>}
            <button onClick={submit} disabled={busy} className="btn">
              {busy ? 'Marking your answers…' : confirmBlank && unanswered > 0 ? 'Yes, hand it in' : 'Hand in for marking'}
            </button>
          </div>
        </div>
      </div>
    </>
  )
}

// ----------------------------------------------------------------- result --

const VERDICT_TEXT = {
  correct: 'Correct',
  partially_correct: 'Partly correct',
  incorrect: 'Incorrect',
  ungraded: 'Could not be marked',
}

function topicScore(items) {
  const scored = items.filter((i) => i.score !== null && i.score !== undefined)
  return { got: scored.reduce((s, i) => s + i.score, 0), of: scored.length }
}

function QuizResult({ result, onClose }) {
  const groups = groupByTopic(result.items)

  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex items-center gap-6">
          <CircledScore value={result.score_pct} draw label={`Overall score ${result.score_pct}%`} />
          <div>
            <h1 className="text-h1">Attempt {result.attempt_number}, marked</h1>
            <p className="mt-1 text-ink-soft">Each answer was checked against the page of your notes it came from.</p>
          </div>
        </div>
        <button onClick={onClose} className="btn-quiet">
          Back to quizzes
        </button>
      </div>

      <section className="border-y border-rule py-4">
        <ul className="flex flex-wrap gap-x-8 gap-y-3">
          {groups.map((g) => {
            const s = topicScore(g.items)
            return (
              <li key={g.topic} className="flex items-baseline gap-2">
                {s.of > 0 ? <Fraction got={s.got} of={s.of} /> : <span className="mark text-2xl">?</span>}
                <span>{g.topic}</span>
              </li>
            )
          })}
        </ul>
        <p className="mt-3 text-sm text-ink-soft">
          Your <Link to="/gap-report" className="link">gap report</Link> turns this into weak, medium and strong
          topics.
        </p>
      </section>

      {groups.map((g) => (
        <section key={g.topic}>
          <h2 className="border-b border-rule pb-2 text-h2">{g.topic}</h2>
          {g.items.map((it) => (
            <QuestionRow
              key={it.id}
              q={it}
              number={result.items.indexOf(it) + 1}
              showExcerpt
              mark={<VerdictMark verdict={it.verdict} />}
            >
              <dl className="mt-3 space-y-1 text-[0.9375rem]">
                <div>
                  <dt className="inline text-ink-faint">Your answer: </dt>
                  <dd className="inline">{it.response || <em className="text-ink-faint">left blank</em>}</dd>
                </div>
                {it.verdict !== 'correct' && (
                  <div>
                    <dt className="inline text-ink-faint">{it.type === 'mcq' ? 'Correct answer: ' : 'A full answer: '}</dt>
                    <dd className="inline">{it.correct_answer}</dd>
                  </div>
                )}
              </dl>
              <p className="mt-3 max-w-prose border-l-2 border-red pl-3 text-[0.9375rem]">
                <span className="sr-only">{VERDICT_TEXT[it.verdict] || 'Not marked'}. </span>
                {it.feedback}
              </p>
            </QuestionRow>
          ))}
        </section>
      ))}
    </>
  )
}

// ----------------------------------------------------------------- shared --

function QuestionRow({ q, number, showExcerpt = false, mark, children }) {
  return (
    <article className="script-row border-b border-rule-soft">
      <div className="script-margin flex flex-col items-end gap-1 pt-5">
        <span className="font-bold text-ink-soft">Q{number}</span>
        {mark}
      </div>
      <div className="script-body py-5">
        <p className="max-w-prose text-[1.0625rem] font-medium">{q.question}</p>
        <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1 text-sm text-ink-faint">
          {q.subtopic && <span>{q.subtopic}</span>}
          <span>
            {showExcerpt
              ? q.type === 'mcq' ? 'Multiple choice' : 'Written answer'
              : q.type === 'mcq' ? 'Choose one' : 'Answer in your own words'}
          </span>
        </div>
        <SourceNote citation={q.citation} excerpt={showExcerpt ? q.source_excerpt : null} />
        {children}
      </div>
    </article>
  )
}

function SourceNote({ citation, excerpt }) {
  const [open, setOpen] = useState(false)
  if (!excerpt) return <p className="source mt-2">{citation}</p>
  return (
    <div className="mt-2">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} className="source hover:underline">
        {citation} {open ? '(hide text)' : '(show text)'}
      </button>
      {open && (
        <blockquote className="mt-2 max-w-prose whitespace-pre-line border-l-2 border-rule pl-3 text-sm text-ink-soft">
          {excerpt}
        </blockquote>
      )}
    </div>
  )
}
