// The teacher's red-pen marks and the student's highlighters.
// Shared by every page so the "marked exam script" language stays consistent.

const HL = { Weak: 'hl-weak', Medium: 'hl-medium', Strong: 'hl-strong', 'Not tested': 'hl-none' }

/** Weak / Medium / Strong as a word with a highlighter stroke (never colour alone). */
export function Status({ status, className = '' }) {
  return <span className={`hl ${HL[status] || 'hl-none'} font-medium text-ink ${className}`}>{status}</span>
}

/** A score circled in red pen. `draw` animates the circle once (respects reduced motion). */
export function CircledScore({ value, size = 'lg', draw = false, label }) {
  const big = size === 'lg'
  const text = value === null || value === undefined ? '—' : `${Math.round(value)}%`
  return (
    <span
      className={`relative inline-flex items-center justify-center ${big ? 'h-24 w-36' : 'h-12 w-20'}`}
      role="img"
      aria-label={label || `Score ${text}`}
    >
      <svg viewBox="0 0 100 60" className="absolute inset-0 h-full w-full overflow-visible" aria-hidden>
        <path
          d="M80 12 C64 2 22 3 9 21 C-2 39 24 57 53 55 C83 53 99 37 90 19 C85 10 73 6 60 6"
          fill="none"
          stroke="var(--color-red)"
          strokeWidth={big ? 2.2 : 2.6}
          strokeLinecap="round"
          className={draw ? 'pen-stroke' : undefined}
          style={draw ? { '--len': 300 } : undefined}
        />
      </svg>
      <span className={`mark relative ${big ? 'text-[2.4rem]' : 'text-xl'}`} aria-hidden>
        {text}
      </span>
    </span>
  )
}

/** "2/3" written in the margin. */
export function Fraction({ got, of }) {
  const g = got % 1 === 0 ? got : got.toFixed(1)
  return (
    <span className="mark text-2xl" aria-label={`${g} of ${of} correct`}>
      {g}/{of}
    </span>
  )
}

export function Tick({ className = 'h-6 w-6' }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-label="Correct" role="img">
      <path d="M3 13 C6 15 8 18 9.5 20 C12 13 16 7 22 3" fill="none" stroke="var(--color-red)" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export function Cross({ className = 'h-6 w-6' }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-label="Incorrect" role="img">
      <path d="M4 4 C9 9 14 15 20 21 M20 3 C14 9 9 15 4 20" fill="none" stroke="var(--color-red)" strokeWidth="2.6" strokeLinecap="round" />
    </svg>
  )
}

/** Half marks: a tick with a short slash. */
export function HalfTick({ className = 'h-6 w-6' }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-label="Partly correct" role="img">
      <path d="M3 13 C6 15 8 18 9.5 20 C12 13 16 7 22 3 M12 16 L19 11" fill="none" stroke="var(--color-red)" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

/** Verdict mark for one quiz answer. */
export function VerdictMark({ verdict }) {
  if (verdict === 'correct') return <Tick />
  if (verdict === 'partially_correct') return <HalfTick />
  if (verdict === 'incorrect') return <Cross />
  return <span className="mark text-xl" aria-label="Not graded">?</span>
}

/** Page heading with an optional line of explanation. */
export function PageHead({ title, children, action }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4 border-b border-rule pb-5">
      <div className="max-w-2xl">
        <h1 className="text-h1">{title}</h1>
        {children && <p className="mt-2 text-ink-soft">{children}</p>}
      </div>
      {action}
    </header>
  )
}
