import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { PageHead, Status } from '../components/Marks.jsx'

function fmt(min) {
  const h = Math.floor(min / 60)
  const m = min % 60
  return h ? (m ? `${h} h ${m} min` : `${h} h`) : `${m} min`
}

export default function RevisionPlan({ onExplain }) {
  const [plan, setPlan] = useState(undefined) // undefined = loading
  const [days, setDays] = useState(5)
  const [hours, setHours] = useState(2)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    api('/plan')
      .then((p) => {
        if (!active) return
        setPlan(p)
        if (p) {
          setDays(p.days_available)
          setHours(p.hours_per_day)
        }
      })
      .catch((err) => {
        if (!active) return
        setError(err.message)
        setPlan(null)
      })
    return () => {
      active = false
    }
  }, [])

  async function build(e) {
    e?.preventDefault()
    setBusy(true)
    setError('')
    try {
      setPlan(await api('/plan', { method: 'POST', body: { days: Number(days), hours_per_day: Number(hours) } }))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  if (plan === undefined) return <p className="text-ink-soft">Loading your plan…</p>

  return (
    <div className="space-y-10">
      <PageHead title="Revision plan">
        A day-by-day plan built from your gap report. Weak topics that come up often in exams get the most time,
        and the plan updates itself each time you retake the quiz.
      </PageHead>

      <form onSubmit={build} className="flex flex-wrap items-end gap-4">
        <label className="text-sm">
          <span className="block font-medium">Days until the exam</span>
          <input
            type="number"
            min={1}
            max={60}
            value={days}
            onChange={(e) => setDays(e.target.value)}
            className="field mt-1 w-32"
          />
        </label>
        <label className="text-sm">
          <span className="block font-medium">Hours a day</span>
          <input
            type="number"
            min={0.5}
            max={12}
            step={0.5}
            value={hours}
            onChange={(e) => setHours(e.target.value)}
            className="field mt-1 w-32"
          />
        </label>
        <button type="submit" disabled={busy} className="btn">
          {busy ? 'Planning…' : plan ? 'Update my plan' : 'Make my plan'}
        </button>
        {error && (
          <p className="w-full text-sm text-red" role="alert">
            {error}{' '}
            {error.includes('quiz first') && (
              <Link to="/quiz" className="link">
                Take the quiz
              </Link>
            )}
          </p>
        )}
      </form>

      {plan && <PlanView plan={plan} onExplain={onExplain} onRetry={build} busy={busy} />}
    </div>
  )
}

function PlanView({ plan, onExplain, onRetry, busy }) {
  const studied = plan.topics.reduce((s, t) => s + t.minutes, 0)

  return (
    <>
      {plan.auto_updated && (
        <section className="border-l-2 border-biro pl-4">
          <p className="font-bold">Your plan changed after quiz attempt {plan.based_on_attempt}.</p>
          {plan.changes.length > 0 && (
            <ul className="mt-1 list-disc pl-5 text-ink-soft">
              {plan.changes.map((c) => (
                <li key={c}>{c}</li>
              ))}
            </ul>
          )}
        </section>
      )}
      {!plan.auto_updated && plan.changes.length > 0 && (
        <details className="text-sm text-ink-soft">
          <summary className="cursor-pointer">What changed since your last plan</summary>
          <ul className="mt-1 list-disc pl-5">
            {plan.changes.map((c) => (
              <li key={c}>{c}</li>
            ))}
          </ul>
        </details>
      )}
      {plan.generated_by !== 'ai' && (
        <p className="text-sm text-ink-soft">
          Standard study steps are shown because the AI is unavailable right now (daily API limit).{' '}
          <button onClick={() => onRetry()} disabled={busy} className="link">
            Try for detailed steps
          </button>
        </p>
      )}

      <section>
        <h2 className="text-h2">Where your time goes</h2>
        <p className="mt-1 text-ink-soft">
          {fmt(studied)} of study over {plan.days_available} day{plan.days_available === 1 ? '' : 's'}, based on
          quiz attempt {plan.based_on_attempt}.
        </p>
        <table className="mt-4 w-full text-[0.9375rem]">
          <tbody>
            {plan.topics.map((t) => (
              <tr key={t.topic} className="border-b border-rule-soft">
                <td className="w-[38%] py-2.5 pr-4 font-medium">{t.topic}</td>
                <td className="w-28 py-2.5 pr-4">
                  <Status status={t.status} className="text-sm" />
                </td>
                <td className="hidden py-2.5 pr-4 sm:table-cell" aria-hidden>
                  <span className="block h-1.5 rounded-full bg-rule-soft">
                    <span className="block h-full rounded-full bg-biro" style={{ width: `${(100 * t.minutes) / studied}%` }} />
                  </span>
                </td>
                <td className="w-24 py-2.5 text-right text-ink-soft">{fmt(t.minutes)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {plan.excluded.length > 0 && (
          <ul className="mt-3 space-y-1 text-sm text-ink-faint">
            {plan.excluded.map((x) => (
              <li key={x.topic}>
                Left out: <span className="font-medium text-ink-soft">{x.topic}</span>. {x.why}.
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h2 className="border-b border-rule pb-2 text-h2">Day by day</h2>
        <ol>
          {plan.days.map((d) => (
            <li key={d.day} className="script-row border-b border-rule-soft">
              <div className="script-margin pt-5">
                <span className="block font-bold">Day {d.day}</span>
                <span className="text-sm text-ink-faint">{fmt(d.minutes)}</span>
              </div>
              <div className="script-body">
                {d.sessions.length === 0 ? (
                  <p className="py-1 text-ink-faint">A free day. Rest, or revise anything you like.</p>
                ) : (
                  <ul className="divide-y divide-rule-soft">
                    {d.sessions.map((s) => (
                      <li key={s.id} className="grid gap-x-5 gap-y-1 py-3 first:pt-0 last:pb-0 sm:grid-cols-[4rem_1fr]">
                        <span className="text-sm font-medium text-ink-soft">{fmt(s.minutes)}</span>
                        <div className="min-w-0">
                          <p className="flex flex-wrap items-baseline gap-x-3">
                            <span className="font-bold">{s.topic}</span>
                            {s.status && <Status status={s.status} className="text-sm" />}
                          </p>
                          <p className="text-ink-soft">{s.focus}</p>
                          <p className="mt-1 max-w-prose">{s.activity}</p>
                          <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1">
                            {s.sources.map((src) => (
                              <span key={src} className="source">
                                {src}
                              </span>
                            ))}
                            {s.topic === 'Re-test' ? (
                              <Link to="/quiz" className="link text-sm">
                                Go to the quiz
                              </Link>
                            ) : (
                              <button onClick={() => onExplain(s.topic)} className="link text-sm">
                                Explain {s.topic}
                              </button>
                            )}
                          </div>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            </li>
          ))}
        </ol>
      </section>
    </>
  )
}
