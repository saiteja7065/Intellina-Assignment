import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { Fraction, PageHead, Status } from '../components/Marks.jsx'

export default function GapReport({ onExplain }) {
  const [report, setReport] = useState(undefined) // undefined = loading, null = no quiz yet
  const [error, setError] = useState('')
  const [refreshing, setRefreshing] = useState(false)

  useEffect(() => {
    let active = true
    api('/gap-report')
      .then((r) => active && setReport(r))
      .catch((err) => {
        if (!active) return
        setError(err.message)
        setReport(null)
      })
    return () => {
      active = false
    }
  }, [])

  async function refresh() {
    setRefreshing(true)
    setError('')
    try {
      setReport(await api('/gap-report?refresh=true'))
    } catch (err) {
      setError(err.message)
    } finally {
      setRefreshing(false)
    }
  }

  if (report === undefined) return <p className="text-ink-soft">Reading your marked quiz…</p>

  if (!report) {
    return (
      <div className="space-y-6">
        <PageHead title="Gap report">Which topics you know, which you half-know, and which you don't, with the reason for each.</PageHead>
        {error && <p className="text-sm text-red">{error}</p>}
        <p>
          Nothing to diagnose yet. <Link to="/quiz" className="link">Take the diagnostic quiz</Link> and your gap
          report appears here.
        </p>
      </div>
    )
  }

  const c = report.counts
  const parts = [
    c.Weak && <span key="w"><Status status="Weak" /> {c.Weak}</span>,
    c.Medium && <span key="m"><Status status="Medium" /> {c.Medium}</span>,
    c.Strong && <span key="s"><Status status="Strong" /> {c.Strong}</span>,
    c['Not tested'] && <span key="n"><Status status="Not tested" /> {c['Not tested']}</span>,
  ].filter(Boolean)

  return (
    <div className="space-y-8">
      <PageHead
        title="Gap report"
        action={
          <Link to="/plan" className="btn">
            Make my revision plan
          </Link>
        }
      >
        From quiz attempt {report.attempt_number}, where you scored {Math.round(report.score_pct ?? 0)}%. The
        topics that most need work, and are most likely to be examined, come first.
      </PageHead>

      <p className="flex flex-wrap gap-x-6 gap-y-2 text-h3" aria-label="Topic counts">
        {parts}
      </p>

      {error && <p className="text-sm text-red">{error}</p>}
      {report.reasons_by === 'fallback' && (
        <p className="text-sm text-ink-soft">
          Short summaries are shown because the AI is unavailable right now (daily API limit).{' '}
          <button onClick={refresh} disabled={refreshing} className="link">
            {refreshing ? 'Trying again…' : 'Try for detailed reasons'}
          </button>
        </p>
      )}

      <ul className="border-t border-rule">
        {report.topics.map((t) => (
          <TopicRow key={t.topic_id} t={t} onExplain={onExplain} />
        ))}
      </ul>

      <p className="max-w-prose text-sm text-ink-faint">
        Weak means below 50% correct, Medium 50 to 79%, Strong 80% or more. A topic your notes don't cover yet
        counts as Weak if it comes up often in past papers. Topics are ordered by priority: how much you missed,
        weighted by how often the topic is examined.
      </p>
    </div>
  )
}

function TopicRow({ t, onExplain }) {
  const [open, setOpen] = useState(false)
  const n = t.past_paper_frequency

  return (
    <li className="script-row border-b border-rule-soft">
      <div className="script-margin pt-5">
        {t.tested ? (
          <Fraction got={t.correct} of={t.questions_graded} />
        ) : (
          <span className="mark text-2xl" aria-label="Not tested">?</span>
        )}
      </div>
      <div className="script-body py-5">
        <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
          <h2 className="text-h3">{t.topic}</h2>
          <Status status={t.status} className="text-[0.9375rem]" />
        </div>

        <p className="mt-2 max-w-prose">{t.reason}</p>

        <p className="mt-2 text-sm text-ink-faint">
          {t.tested && `${Math.round(t.accuracy_pct)}% correct. `}
          Came up in {n} past-paper question{n === 1 ? '' : 's'}.
          {t.priority_score > 0 && ` Priority ${t.priority_score}.`}
        </p>

        {t.subtopics.length > 0 && (
          <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-sm">
            {t.subtopics.map((st) => {
              const s = st.accuracy_pct < 50 ? 'Weak' : st.accuracy_pct < 80 ? 'Medium' : 'Strong'
              return (
                <li key={st.name}>
                  <span className={`hl ${s === 'Weak' ? 'hl-weak' : s === 'Medium' ? 'hl-medium' : 'hl-strong'}`}>
                    {st.name}
                  </span>{' '}
                  <span className="text-ink-faint">
                    {st.correct % 1 === 0 ? st.correct : st.correct.toFixed(1)}/{st.total}
                  </span>
                  <span className="sr-only"> ({s})</span>
                </li>
              )
            })}
          </ul>
        )}

        <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-sm">
          {t.missed.length > 0 && (
            <button onClick={() => setOpen(!open)} aria-expanded={open} className="link">
              {open ? 'Hide' : 'Show'} the {t.missed.length} question{t.missed.length === 1 ? '' : 's'} you missed
            </button>
          )}
          {t.status !== 'Strong' && (
            <button onClick={() => onExplain(t.topic)} className="link">
              Explain {t.topic}
            </button>
          )}
        </div>

        {open && (
          <ul className="mt-3 space-y-4">
            {t.missed.map((m) => (
              <li key={m.question_id} className="max-w-prose border-l-2 border-red pl-3 text-[0.9375rem]">
                <p className="font-medium">{m.question}</p>
                <p className="mt-1">
                  <span className="text-ink-faint">You: </span>
                  {m.response || <em className="text-ink-faint">left blank</em>}
                </p>
                <p>
                  <span className="text-ink-faint">Correct: </span>
                  {m.correct_answer}
                </p>
                <p className="source mt-1">{m.citation}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </li>
  )
}
