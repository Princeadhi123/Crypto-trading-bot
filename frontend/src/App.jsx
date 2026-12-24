import React, { memo, useState, useEffect, useRef } from 'react'
import { BrowserRouter, Routes, Route, NavLink, useLocation } from 'react-router-dom'
import {
  LayoutDashboard, TrendingUp, Briefcase, History,
  Settings, Zap, Circle, Radio, LogOut, FlaskConical, NotebookText, Workflow, Menu, X
} from 'lucide-react'
import { useOverview } from './hooks'
import { Notice } from './components/ui'
import Dashboard from './pages/Dashboard'
import Strategies from './pages/Strategies'
import Portfolio from './pages/Portfolio'
import Trades from './pages/Trades'
import SettingsPage from './pages/SettingsPage'
import Backtest from './pages/Backtest'
import Research from './pages/Research'
import Architecture from './pages/Architecture'
import LoginPage from './pages/LoginPage'
import { botApi } from './api'
import { clearAuthToken, isAuthenticated } from './auth'

// Without live numbers, so they are not drawn again with every answer of the bot
const [TradesPage, BacktestPage, ResearchPage, ArchitecturePage] = [Trades, Backtest, Research, Architecture].map(page => memo(page))

const NAV_GROUPS = [
  {
    label: 'Overview',
    items: [
      { path: '/', label: 'Dashboard', icon: LayoutDashboard },
      { path: '/portfolio', label: 'Portfolio', icon: Briefcase },
    ],
  },
  {
    label: 'Trading',
    items: [
      { path: '/strategies', label: 'Strategies', icon: TrendingUp },
      { path: '/trades', label: 'Trade History', icon: History },
    ],
  },
  {
    label: 'Intelligence',
    items: [
      { path: '/backtest', label: 'Backtesting Lab', icon: FlaskConical },
      { path: '/research', label: 'Research Notes', icon: NotebookText },
    ],
  },
  {
    label: 'System',
    items: [
      { path: '/architecture', label: 'Architecture', icon: Workflow },
      { path: '/settings', label: 'Settings', icon: Settings },
    ],
  },
]

function NavItem({ path, label, icon: Icon }) {
  return (
    <NavLink
      to={path}
      end={path === '/'}
      className={({ isActive }) =>
        `flex items-center gap-3 px-3 py-2 rounded-lg text-[13px] font-medium transition-all duration-150 ${
          isActive ? 'nav-active' : 'nav-item'
        }`
      }
    >
      <Icon size={15} strokeWidth={1.8} />
      {label}
    </NavLink>
  )
}

function Logo() {
  return (
    <div className="flex items-center gap-3">
      <div
        className="w-8 h-8 rounded-xl flex items-center justify-center flex-shrink-0"
        style={{
          background: 'linear-gradient(135deg, #10b981 0%, #3b82f6 100%)',
          boxShadow: '0 0 16px rgba(16,185,129,0.3)',
        }}
      >
        <Zap size={15} color="white" strokeWidth={2.5} />
      </div>
      <div>
        <div className="text-[13px] font-bold tracking-tight" style={{ color: 'var(--text-primary)' }}>
          CryptoBot Pro
        </div>
        <div className="text-[10px] font-medium" style={{ color: 'var(--text-muted)' }}>
          v2.1 · Quant Edition
        </div>
      </div>
    </div>
  )
}

function LiveStatus({ status }) {
  const color = { Live: '#34d399', Offline: '#f87171', Connecting: '#94a3b8' }[status]
  return (
    <div className="flex items-center gap-2">
      {status === 'Live' ? <div className="live-dot" /> : <Circle size={7} style={{ color, fill: color }} />}
      <span className="text-[11px] font-medium" style={{ color }}>{status}</span>
    </div>
  )
}

/** The menu and the page. On phones the menu slides in over the page, on wider screens it is always visible. */
function Layout({ status, problem, onLogout, children }) {
  const [menuOpen, setMenuOpen] = useState(false)
  const closeButton = useRef(null)
  const location = useLocation()

  // A tap on any menu link, or the browser's back button, closes the menu
  useEffect(() => setMenuOpen(false), [location])

  useEffect(() => {
    if (!menuOpen) return
    const openButton = document.activeElement
    const closeOnEscape = (e) => { if (e.key === 'Escape') setMenuOpen(false) }
    closeButton.current.focus()
    window.addEventListener('keydown', closeOnEscape)
    return () => {
      window.removeEventListener('keydown', closeOnEscape)
      openButton?.focus()
    }
  }, [menuOpen])

  return (
    <div className="full-height flex flex-col md:flex-row overflow-hidden" style={{ backgroundColor: 'var(--bg-base)' }}>

      {/* ── Top bar (phones) ────────────────────────────────── */}
      <header
        className="md:hidden flex-shrink-0 flex items-center h-14 pl-1 pr-4"
        style={{ backgroundColor: 'var(--bg-surface)', borderBottom: '1px solid var(--border)' }}
      >
        <button onClick={() => setMenuOpen(true)} className="p-3 mr-1 rounded-lg text-slate-400"
          aria-label="Open menu" aria-expanded={menuOpen} aria-controls="menu">
          <Menu size={20} />
        </button>
        <Logo />
        <div className="ml-auto"><LiveStatus status={status} /></div>
      </header>

      {/* ── Sidebar ─────────────────────────────────────────── */}
      {menuOpen && <div onClick={() => setMenuOpen(false)} className="md:hidden fixed inset-0 z-30 bg-black/60 animate-fade-in" />}
      <aside
        id="menu"
        className={`fixed inset-y-0 left-0 z-40 w-64 flex flex-col duration-200 motion-reduce:transition-none
          md:static md:w-56 md:flex-shrink-0 md:visible md:translate-x-0
          ${menuOpen ? 'transition-transform' : 'transition-[transform,visibility] -translate-x-full invisible'}`}
        style={{
          backgroundColor: 'var(--bg-surface)',
          borderRight: '1px solid var(--border)',
        }}
      >
        <div className="flex items-center justify-between h-14 pl-4 pr-1 md:h-auto md:py-5" style={{ borderBottom: '1px solid var(--border)' }}>
          <Logo />
          <button ref={closeButton} onClick={() => setMenuOpen(false)} className="md:hidden p-3 rounded-lg text-slate-400" aria-label="Close menu">
            <X size={20} />
          </button>
        </div>

        {/* Nav */}
        <nav className="flex-1 overflow-y-auto px-3 py-3 space-y-4">
          {NAV_GROUPS.map(({ label, items }) => (
            <div key={label}>
              <div
                className="text-[9px] font-semibold uppercase tracking-widest px-3 mb-1.5"
                style={{ color: 'var(--text-muted)' }}
              >
                {label}
              </div>
              <div className="space-y-0.5">
                {items.map((item) => <NavItem key={item.path} {...item} />)}
              </div>
            </div>
          ))}
        </nav>

        {/* Status footer */}
        <div className="px-4 pb-4 pt-3" style={{ borderTop: '1px solid var(--border)' }}>
          <div className="flex items-center justify-between mb-2.5">
            <LiveStatus status={status} />
            <Radio size={11} style={{ color: status === 'Live' ? '#34d399' : 'var(--text-muted)' }} />
          </div>
          <button
            onClick={onLogout}
            className="flex items-center gap-2 w-full px-2 py-1.5 rounded-lg text-[11px] font-medium transition-all duration-150"
            style={{ color: 'var(--text-muted)', background: 'none', border: 'none', cursor: 'pointer' }}
            onMouseEnter={e => { e.currentTarget.style.color = '#f87171'; e.currentTarget.style.background = 'rgba(239,68,68,0.08)' }}
            onMouseLeave={e => { e.currentTarget.style.color = 'var(--text-muted)'; e.currentTarget.style.background = 'none' }}
          >
            <LogOut size={12} />
            Sign out
          </button>
        </div>
      </aside>

      {/* ── Main: the key makes every page start at its top ──── */}
      <main key={location.pathname} className="flex-1 min-w-0 overflow-y-auto overflow-x-hidden md:overflow-x-auto" style={{ backgroundColor: 'var(--bg-base)' }}>
        {problem && <div className="sticky top-0 z-20 p-3" style={{ backgroundColor: 'var(--bg-base)' }}><Notice tone="red">{problem}</Notice></div>}
        {children}
      </main>
    </div>
  )
}

export default function App() {
  const [authenticated, setAuthenticated] = useState(isAuthenticated)
  const [expired, setExpired] = useState(false)
  const { overview, problem, refresh } = useOverview(authenticated)

  useEffect(() => {
    const endSession = () => { setExpired(true); setAuthenticated(false) }
    window.addEventListener('session-ended', endSession)
    // Without a password in backend/.env (local use) there is nothing to log in to
    botApi.authStatus().then(({ auth_required }) => { if (!auth_required) setAuthenticated(true) }).catch(() => {})
    return () => window.removeEventListener('session-ended', endSession)
  }, [])

  const handleLogin = () => {
    setExpired(false)
    setAuthenticated(true)
  }

  const handleLogout = () => {
    clearAuthToken()
    setAuthenticated(false)
  }

  if (!authenticated) {
    return <LoginPage onLogin={handleLogin} notice={expired ? 'Your session has expired. Please sign in again.' : ''} />
  }

  return (
    <BrowserRouter>
      <Layout status={problem ? 'Offline' : overview ? 'Live' : 'Connecting'} problem={problem} onLogout={handleLogout}>
        <Routes>
          <Route path="/" element={<Dashboard overview={overview} refresh={refresh} />} />
          <Route path="/strategies" element={<Strategies overview={overview} />} />
          <Route path="/portfolio" element={<Portfolio overview={overview} />} />
          <Route path="/trades" element={<TradesPage version={overview?.trades_version} />} />
          <Route path="/backtest" element={<BacktestPage running={overview?.is_running} />} />
          <Route path="/research" element={<ResearchPage />} />
          <Route path="/architecture" element={<ArchitecturePage />} />
          <Route path="/settings" element={<SettingsPage overview={overview} refresh={refresh} />} />
        </Routes>
      </Layout>
    </BrowserRouter>
  )
}
