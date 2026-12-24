import React, { useState, useEffect } from 'react'
import { Settings, Save, AlertTriangle, Key } from 'lucide-react'
import { botApi, errorText } from '../api'
import { useData } from '../hooks'
import { Notice, PageHeader, SkeletonCard } from '../components/ui'

const STRATEGIES = [
  { id: 'btc_trend', label: 'BTC+ETH Trend', note: 'the default' },
  { id: 'trend_mix', label: 'BTC+ETH Trend Mix', note: 'new' },
  { id: 'donchian', label: 'Donchian Ensemble', note: '20 most traded coins' },
  { id: 'llm_overseer', label: 'LLM Overseer', note: 'experimental' },
  { id: 'encoder', label: 'Encoder Filter', note: 'experimental' },
]
const MODES = [
  { paper: true, title: 'Paper Trading', text: 'Simulated trades with virtual money. Nothing real is at risk. Recommended for testing.' },
  { paper: false, title: 'Live Trading', text: 'Real trades on the exchange, with your own money. Needs API keys.' },
]
const Code = ({ children }) => <code className="text-blue-400 bg-blue-500/10 px-1 rounded">{children}</code>
const inCents = (settings) => ({ ...settings, paper_balance: Number(settings.paper_balance.toFixed(2)) })

export default function SettingsPage({ overview, refresh }) {
  const { data, error: loadError } = useData(botApi.getSettings, [], null)
  const [saved, setSaved] = useState(null)        // on the server
  const [draft, setDraft] = useState(null)        // on this page
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState(null)

  const show = (settings) => { setSaved(inCents(settings)); setDraft(inCents(settings)) }
  useEffect(() => { if (data) show(data) }, [data])

  if (!draft) {
    return (
      <div className="p-4 md:p-6 space-y-5">
        <PageHeader title="Settings" subtitle="Loading…" />
        {loadError ? <Notice tone="red">{errorText(loadError, 'The settings could not be loaded. Trying again…')}</Notice> : [1, 2, 3].map(i => <SkeletonCard key={i} />)}
      </div>
    )
  }

  const change = (values) => { setDraft({ ...draft, ...values }); setMessage(null) }
  const balance = Number(draft.paper_balance)
  const newBalance = balance !== saved.paper_balance
  const newStrategies = [...draft.active_strategies].sort().join() !== [...saved.active_strategies].sort().join()
  const changed = newBalance || newStrategies || draft.max_drawdown_percent !== saved.max_drawdown_percent
    || draft.paper_trading_enabled !== saved.paper_trading_enabled
  const mistake = !draft.active_strategies.length ? 'Choose at least one strategy. To stop trading, press Stop Bot on the Dashboard.'
    : newBalance && !(balance >= 1 && balance <= 10_000_000) ? 'The virtual cash must be between $1 and $10,000,000.' : null

  const save = async () => {
    if (newStrategies && overview?.is_running && !window.confirm('Change the active strategies?\n\n'
      + 'Within a minute, the bot sells what the new choice does not want, and buys what it does.')) return
    setSaving(true)
    setMessage(null)
    try {
      const answer = await botApi.saveSettings({
        ...draft,
        paper_balance: newBalance ? balance : null,           // trades change it while this page is open: send only an edited one
      })
      show(answer)
      setMessage(answer.mode_waits_for_start
        ? { text: `Saved. The change to ${answer.paper_trading_enabled ? 'virtual' : 'real'} money takes effect when you stop the bot and start it again.` }
        : { saved: true })
      refresh()
    } catch (problem) {
      setMessage({ tone: 'red', text: `Not saved. ${errorText(problem)}` })
    }
    setSaving(false)
  }

  const toggle = (id) => change({
    active_strategies: draft.active_strategies.includes(id) ? draft.active_strategies.filter(s => s !== id) : [...draft.active_strategies, id],
  })

  return (
    <div className="p-4 md:p-6 space-y-5 animate-fade-in">
      <PageHeader
        title="Settings"
        subtitle="What the bot trades, and how much it may lose"
        actions={
          <button onClick={save} disabled={saving || !changed || mistake !== null} className="btn-primary">
            <Save size={12} />
            {saving ? 'Saving…' : message?.saved ? 'Saved' : 'Save Settings'}
          </button>
        }
      />
      {mistake && <Notice>{mistake}</Notice>}
      {message?.text && <Notice tone={message.tone}>{message.text}</Notice>}

      <div className="card space-y-4">
        <h2 className="text-[13px] font-semibold flex items-center gap-2" style={{ color: 'var(--text-primary)' }}>
          <Settings size={14} style={{ color: '#10b981' }} /> Trading Mode
        </h2>
        <div className="flex flex-col sm:flex-row gap-3 sm:gap-4">
          {MODES.map(({ paper, title, text }) => {
            const chosen = draft.paper_trading_enabled === paper
            const colors = paper ? 'border-emerald-500/40 bg-emerald-500/10' : 'border-red-500/40 bg-red-500/10'
            return (
              <button key={title} onClick={() => change({ paper_trading_enabled: paper })} aria-pressed={chosen}
                className={`flex-1 rounded-lg p-4 border transition-all ${chosen ? colors : 'border-slate-600/30 hover:border-slate-500/50'}`}>
                <div className="text-sm font-semibold text-slate-200 mb-1">{title}</div>
                <p className="text-xs text-slate-400">{text}</p>
                {chosen && (
                  <div className={`mt-2 text-xs font-medium ${paper ? 'text-emerald-400' : 'text-red-400'}`}>
                    {overview && overview.paper_trading !== paper ? 'Selected, but not in use yet' : '✓ In use'}
                  </div>
                )}
              </button>
            )
          })}
        </div>

        {draft.paper_trading_enabled && (
          <div>
            <label htmlFor="balance" className="text-sm text-slate-300 font-medium">Free virtual cash (USD)</label>
            <input id="balance" type="number" min={1} max={10000000} step={0.01} value={draft.paper_balance}
              onChange={e => change({ paper_balance: e.target.value })} className="input-field mt-1.5" style={{ display: 'block', width: 192 }} />
            <p className="text-xs text-muted mt-1.5">
              The part of the account that is not in coins. A new amount also starts the drawdown limit afresh.
            </p>
          </div>
        )}
      </div>

      <div className="card">
        <h2 className="text-[13px] font-semibold flex items-center gap-2 mb-4" style={{ color: 'var(--text-primary)' }}>
          <AlertTriangle size={14} style={{ color: '#f59e0b' }} /> Drawdown Limit
        </h2>
        <div className="flex justify-between items-center gap-4 mb-2">
          <label htmlFor="drawdown" className="text-xs text-slate-400">
            The bot stops buying when the account has fallen this far from its highest value. These strategies have fallen up to 49%
            in backtests, so a low limit can stop them during a normal dip.
          </label>
          <span className="text-sm font-bold text-emerald-400">{draft.max_drawdown_percent}%</span>
        </div>
        <input id="drawdown" type="range" min={1} max={50} step={0.5} value={draft.max_drawdown_percent}
          onChange={e => change({ max_drawdown_percent: Number(e.target.value) })}
          className="w-full h-1.5 rounded-full cursor-pointer" style={{ accentColor: '#22c55e' }} />
        <div className="flex justify-between text-xs text-muted mt-1"><span>1%</span><span>50%</span></div>
        <p className="text-xs text-slate-400 mt-4">
          Apart from this limit, every coin has an emergency stop: it is sold at once when it falls 25% below its purchase price.
        </p>
      </div>

      <div className="card space-y-4">
        <h2 className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>Active Strategies</h2>
        <p className="text-xs text-slate-400">With several strategies, each gets an equal share of the money.</p>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          {STRATEGIES.map(({ id, label, note }) => {
            const active = draft.active_strategies.includes(id)
            return (
              <button key={id} onClick={() => toggle(id)} aria-pressed={active}
                className={`flex items-center gap-2 px-3 py-2.5 rounded-lg border text-sm font-medium transition-all text-left ${
                  active
                    ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                    : 'border-slate-600/30 text-slate-400 hover:border-slate-500/50'
                }`}>
                <div className={`w-2 h-2 rounded-full flex-shrink-0 ${active ? 'bg-emerald-400' : 'bg-slate-600'}`} />
                {label} <span className="text-xs font-normal text-muted">{note}</span>
              </button>
            )
          })}
        </div>
      </div>

      <div className="card space-y-4">
        <h2 className="text-[13px] font-semibold flex items-center gap-2" style={{ color: 'var(--text-primary)' }}>
          <Key size={14} className="text-muted" /> Exchange API Keys
        </h2>
        <div className="rounded-lg p-3 text-xs text-slate-400 leading-relaxed" style={{ backgroundColor: 'rgba(59,130,246,0.06)', border: '1px solid rgba(59,130,246,0.15)' }}>
          Paper trading needs none. For real trading, set <Code>EXCHANGE_NAME</Code>, <Code>API_KEY</Code>, <Code>API_SECRET</Code> and{' '}
          <Code>PAPER_TRADING=false</Code> in the file <Code>backend/.env</Code> on the server, and restart the backend. Binance is the
          default and the only exchange used in testing. Other exchanges come from the CCXT library and may behave differently.
        </div>
      </div>

      {!draft.paper_trading_enabled && (
        <Notice tone="red">
          <strong>Live trading uses real money.</strong> Only paper trading has been tested with the current strategies, and no automated
          system can guarantee profits.
        </Notice>
      )}
    </div>
  )
}
