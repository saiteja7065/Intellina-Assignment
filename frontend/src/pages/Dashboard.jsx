import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api.js'
import { CircledScore, PageHead, Status } from '../components/Marks.jsx'

const BIRO = '#2b4ead'
const RULE = '#e4ebf3'
const THRESHOLD = '#e8a0aa'

const pct = (v) => (v === null || v === undefined ? '—' : `${Math.round(v)}%`)
const signed = (v) => (v > 0 ? `+${Math.round(v)}` : `${Math.round(v)}`)

export default function Dashboard() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    api('/progress')
      .then((d) => active && setData(d))
      .catch((err) => active && setError(err.message))
    return () => {
      active = false
    }
  }, [])

  if (error) return <p className="text-sm text-red">{error}</p>
  if (!data) return <p className="text-ink-soft">Loading your progress…</p>

  const attempts = data.attempts
  const head = <PageHead title="Progress">How your marks change from one quiz attempt to the next, overall and topic by topic.</PageHead>

  if (attempts.length === 0) {
    return (
      <div className="space-y-6">
        {head}
        <p>
          No marked quizzes yet. <Link to="/quiz" className="link">Take the diagnostic quiz</Link> to start tracking
          your progress.
        </p>
      </div>
    )
  }

  const first = attempts[0]
  const latest = attempts[attempts.length - 1]
  const strong = data.topics.filter((t) => t.status === 'Strong').length
  const diff = latest.score_pct - first.score_pct

  return (
    <div className="space-y-12">
      {head}

      <section className="flex flex-wrap items-center gap-x-8 gap-y-4">
        <CircledScore value={latest.score_pct} label={`Latest score ${latest.score_pct}%`} />
        <div className="max-w-md">
          <p className="text-h3">
            {attempts.length === 1
              ? `Attempt ${latest.attempt_number} is your starting point.`
              : diff === 0
                ? `Level with attempt ${first.attempt_number}.`
                : `${diff > 0 ? 'Up' : 'Down'} ${Math.abs(Math.round(diff))} points since attempt ${first.attempt_number}.`}
          </p>
          <p className="mt-1 text-ink-soft">
            {attempts.length} quiz{attempts.length === 1 ? '' : 'zes'} marked. {strong} of {data.topics.length} topics
            are <Status status="Strong" /> on your latest attempt.
          </p>
        </div>
      </section>

      <section>
        <h2 className="text-h2">Overall score</h2>
        <p className="mt-1 text-sm text-ink-soft">The dashed lines are the Weak (50%) and Strong (80%) boundaries.</p>
        <ScoreChart attempts={attempts} />
      </section>

      <section>
        <h2 className="text-h2">Topic by topic</h2>
        <p className="mt-1 text-sm text-ink-soft">Each dot is one attempt. The filled dot is your latest.</p>
        <ul className="mt-3 border-t border-rule">
          {data.topics.map((t) => (
            <TopicRow key={t.topic} t={t} />
          ))}
        </ul>
        <DataTable attempts={attempts} topics={data.topics} />
      </section>
    </div>
  )
}

// ---------------------------------------------------------------- charts --

function ScoreChart({ attempts }) {
  const [hover, setHover] = useState(null)
  const W = 720
  const H = 240
  const pad = { l: 40, r: 24, t: 16, b: 32 }
  const iw = W - pad.l - pad.r
  const ih = H - pad.t - pad.b
  const n = attempts.length
  const x = (i) => pad.l + (n === 1 ? iw / 2 : (i * iw) / (n - 1))
  const y = (v) => pad.t + ih - (v / 100) * ih
  const pts = attempts.map((a, i) => ({ ...a, cx: x(i), cy: y(a.score_pct ?? 0) }))
  const path = pts.map((p, i) => `${i ? 'L' : 'M'}${p.cx},${p.cy}`).join(' ')
  const last = pts[pts.length - 1]

  return (
    <div className="relative mt-4">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="Overall score by attempt">
        {[0, 25, 50, 75, 100].map((v) => (
          <g key={v}>
            <line x1={pad.l} x2={W - pad.r} y1={y(v)} y2={y(v)} stroke={RULE} strokeWidth="1" />
            <text x={pad.l - 8} y={y(v) + 4} textAnchor="end" fill="#667085" fontSize="11">
              {v}%
            </text>
          </g>
        ))}
        {[50, 80].map((v) => (
          <line key={v} x1={pad.l} x2={W - pad.r} y1={y(v)} y2={y(v)} stroke={THRESHOLD} strokeWidth="1.5" strokeDasharray="5 4" />
        ))}
        {pts.map((p) => (
          <text key={p.attempt_number} x={p.cx} y={H - 10} textAnchor="middle" fill="#465066" fontSize="11">
            Attempt {p.attempt_number}
          </text>
        ))}
        {hover !== null && (
          <line x1={pts[hover].cx} x2={pts[hover].cx} y1={pad.t} y2={pad.t + ih} stroke="#c9d7e6" strokeWidth="1" />
        )}
        {n > 1 && <path d={path} fill="none" stroke={BIRO} strokeWidth="2" strokeLinejoin="round" />}
        {pts.map((p, i) => (
          <g key={p.attempt_number}>
            <circle cx={p.cx} cy={p.cy} r="5" fill={BIRO} stroke="#fff" strokeWidth="2" />
            <circle
              cx={p.cx}
              cy={p.cy}
              r="18"
              fill="transparent"
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
            />
          </g>
        ))}
        <text
          x={last.cx + (n === 1 ? 10 : -10)}
          y={last.cy - 12}
          textAnchor={n === 1 ? 'start' : 'end'}
          fill="#1d2433"
          fontSize="13"
          fontWeight="700"
        >
          {pct(last.score_pct)}
        </text>
      </svg>
      {hover !== null && (
        <div
          className="pointer-events-none absolute -translate-x-1/2 -translate-y-full rounded-md bg-ink px-2.5 py-1.5 text-xs text-white shadow"
          style={{ left: `${(pts[hover].cx / W) * 100}%`, top: `${(pts[hover].cy / H) * 100}%`, marginTop: -10 }}
        >
          Attempt {pts[hover].attempt_number}: {pct(pts[hover].score_pct)}
          <br />
          <span className="text-rule">{new Date(pts[hover].submitted_at + 'Z').toLocaleDateString()}</span>
        </div>
      )}
      {n === 1 && <p className="text-sm text-ink-soft">Take the quiz again to see your score change.</p>}
    </div>
  )
}

function TopicRow({ t }) {
  const [hover, setHover] = useState(null)
  const s = t.series

  let summary
  if (s.length === 0) summary = 'Not in a quiz yet'
  else if (s.length === 1) summary = `${pct(s[0].accuracy_pct)} on attempt ${s[0].attempt_number}`
  else summary = `${pct(t.first)} on attempt ${s[0].attempt_number}, ${pct(t.latest)} on attempt ${s[s.length - 1].attempt_number}`

  return (
    <li className="grid gap-x-6 gap-y-2 border-b border-rule-soft py-4 sm:grid-cols-[15rem_1fr_17rem] sm:items-center">
      <div>
        <p className="font-bold">{t.topic}</p>
        <Status status={t.status} className="text-sm" />
      </div>

      <div className="relative h-7" aria-hidden>
        <div className="absolute inset-x-0 top-1/2 h-1 -translate-y-1/2 rounded-full bg-rule-soft" />
        {[50, 80].map((v) => (
          <div key={v} className="absolute top-0 h-7 border-l-[1.5px] border-dashed border-margin" style={{ left: `${v}%` }} />
        ))}
        {s.length > 1 && (
          <div
            className="absolute top-1/2 h-0.5 -translate-y-1/2 bg-biro/40"
            style={{ left: `${Math.min(t.first, t.latest)}%`, width: `${Math.abs(t.latest - t.first)}%` }}
          />
        )}
        {s.map((p, i) => {
          const isLatest = i === s.length - 1
          return (
            <div
              key={p.attempt_number}
              className="absolute top-1/2 -translate-x-1/2 -translate-y-1/2 p-1.5"
              style={{ left: `${p.accuracy_pct}%` }}
              onMouseEnter={() => setHover(i)}
              onMouseLeave={() => setHover(null)}
            >
              <div
                className={`h-3 w-3 rounded-full border-2 ${isLatest ? 'border-biro bg-biro' : 'border-biro bg-sheet'}`}
              />
              {hover === i && (
                <div className="pointer-events-none absolute bottom-full left-1/2 z-10 mb-1 -translate-x-1/2 whitespace-nowrap rounded-md bg-ink px-2 py-1 text-xs text-white shadow">
                  Attempt {p.attempt_number}: {pct(p.accuracy_pct)}
                </div>
              )}
            </div>
          )
        })}
      </div>

      <p className="text-sm text-ink-soft sm:text-right">
        {summary}
        {t.change !== null && <span className="ml-1 font-bold text-ink">({signed(t.change)})</span>}
      </p>
    </li>
  )
}

function DataTable({ attempts, topics }) {
  return (
    <details className="mt-5 text-sm">
      <summary className="cursor-pointer text-biro">Show as a table</summary>
      <div className="mt-2 overflow-x-auto">
        <table className="w-full text-left">
          <thead>
            <tr className="border-b border-rule text-ink-soft">
              <th className="py-2 pr-4 font-medium">Topic</th>
              {attempts.map((a) => (
                <th key={a.attempt_number} className="py-2 pr-4 font-medium">
                  Attempt {a.attempt_number}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {topics.map((t) => (
              <tr key={t.topic} className="border-b border-rule-soft">
                <td className="py-2 pr-4">{t.topic}</td>
                {attempts.map((a) => (
                  <td key={a.attempt_number} className="py-2 pr-4 text-ink-soft">
                    {pct(a.topics[t.topic])}
                  </td>
                ))}
              </tr>
            ))}
            <tr className="font-bold">
              <td className="py-2 pr-4">Overall</td>
              {attempts.map((a) => (
                <td key={a.attempt_number} className="py-2 pr-4">
                  {pct(a.score_pct)}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </details>
  )
}
