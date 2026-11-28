import { useState } from 'react'
import { BrowserRouter, Navigate, NavLink, Route, Routes } from 'react-router-dom'
import Dashboard from './pages/Dashboard.jsx'
import GapReport from './pages/GapReport.jsx'
import Login from './pages/Login.jsx'
import Quiz from './pages/Quiz.jsx'
import RevisionPlan from './pages/RevisionPlan.jsx'
import Upload from './pages/Upload.jsx'
import TopicChat from './components/TopicChat.jsx'

const NAV = [
  { to: '/upload', label: 'Your material' },
  { to: '/quiz', label: 'Quiz' },
  { to: '/gap-report', label: 'Gap report' },
  { to: '/plan', label: 'Revision plan' },
  { to: '/dashboard', label: 'Progress' },
]

function loadUser() {
  try {
    return JSON.parse(localStorage.getItem('user'))
  } catch {
    return null
  }
}

export default function App() {
  const [user, setUser] = useState(loadUser)
  // "Explain this topic" side panel, available on every page
  const [chat, setChat] = useState({ open: false, topic: '' })
  const explain = (topic = '') => setChat({ open: true, topic })

  function handleLogin(u) {
    localStorage.setItem('user', JSON.stringify(u))
    setUser(u)
  }

  function handleLogout() {
    localStorage.removeItem('user')
    setUser(null)
  }

  if (!user) return <Login onLogin={handleLogin} />

  return (
    <BrowserRouter>
      <div className="min-h-screen">
        <header className="border-b border-rule bg-paper">
          <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-x-8 gap-y-2 px-5 py-3">
            <span className="text-h3 font-bold tracking-tight">
              GapFinder
            </span>
            <nav className="-mb-3 flex gap-5 overflow-x-auto text-[0.9375rem] [scrollbar-width:none] [&::-webkit-scrollbar]:hidden" aria-label="Main">
              {NAV.map((n) => (
                <NavLink
                  key={n.to}
                  to={n.to}
                  className={({ isActive }) =>
                    `whitespace-nowrap border-b-2 pb-3 pt-1 ${
                      isActive ? 'border-biro font-bold text-ink' : 'border-transparent text-ink-soft hover:text-ink'
                    }`
                  }
                >
                  {n.label}
                </NavLink>
              ))}
            </nav>
            <div className="ml-auto flex items-center gap-4 text-sm">
              <button onClick={() => explain(chat.topic)} className="btn-quiet py-1.5 text-sm">
                Explain a topic
              </button>
              <span className="text-ink-soft">{user.name}</span>
              <button onClick={handleLogout} className="link font-normal">
                Log out
              </button>
            </div>
          </div>
        </header>

        <main className="mx-auto max-w-5xl px-5 pb-20 pt-10">
          <Routes>
            <Route path="/upload" element={<Upload user={user} />} />
            <Route path="/quiz" element={<Quiz user={user} />} />
            <Route path="/gap-report" element={<GapReport user={user} onExplain={explain} />} />
            <Route path="/plan" element={<RevisionPlan user={user} onExplain={explain} />} />
            <Route path="/dashboard" element={<Dashboard user={user} />} />
            <Route path="*" element={<Navigate to="/upload" replace />} />
          </Routes>
        </main>

        <TopicChat
          open={chat.open}
          topic={chat.topic}
          onTopicChange={(topic) => setChat((c) => ({ ...c, topic }))}
          onClose={() => setChat((c) => ({ ...c, open: false }))}
        />
      </div>
    </BrowserRouter>
  )
}
