import { useState } from 'react'
import { CircledScore } from '../components/Marks.jsx'

export default function Login({ onLogin }) {
  const [email, setEmail] = useState('student@demo.com')
  const [password, setPassword] = useState('demo123')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  async function handleSubmit(e) {
    e.preventDefault()
    setError('')
    setLoading(true)
    try {
      const res = await fetch('/api/login', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      })
      const data = await res.json()
      if (!res.ok) throw new Error(data.detail || 'Login failed')
      onLogin(data)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center px-5 py-12">
      <div className="grid w-full max-w-4xl items-center gap-12 md:grid-cols-[1fr_24rem]">
        <section className="max-w-md">
          <p className="text-h3 font-bold">
            GapFinder
          </p>
          <h1 className="mt-6 text-h1">Find out what you don't know yet, before the exam does.</h1>
          <p className="mt-4 text-ink-soft">
            Upload your syllabus, notes and past papers. Take a short quiz written from your own material, and get
            back a marked diagnosis and a revision plan that fits the days you have left.
          </p>
          <div className="mt-8 flex items-center gap-4 text-sm text-ink-soft">
            <CircledScore value={62} size="sm" label="Example mark: 62%" />
            <span>Every quiz comes back marked, topic by topic, with the page to re-read.</span>
          </div>
        </section>

        <form onSubmit={handleSubmit} className="sheet overflow-hidden">
          <div className="border-b border-rule px-6 py-4">
            <h2 className="text-h3">Sign in</h2>
          </div>
          <div>
            <div className="space-y-4 p-6">
              <label className="block">
                <span className="text-sm font-medium">Email</span>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="field mt-1"
                  autoComplete="username"
                  required
                />
              </label>
              <label className="block">
                <span className="text-sm font-medium">Password</span>
                <input
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="field mt-1"
                  autoComplete="current-password"
                  required
                />
              </label>

              {error && (
                <p className="text-sm text-red" role="alert">
                  {error}. Check the email and password and try again.
                </p>
              )}

              <button type="submit" disabled={loading} className="btn w-full justify-center">
                {loading ? 'Signing in…' : 'Sign in'}
              </button>
              <p className="text-xs text-ink-faint">Demo account: student@demo.com, password demo123</p>
            </div>
          </div>
        </form>
      </div>
    </div>
  )
}
