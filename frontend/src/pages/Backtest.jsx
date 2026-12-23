import React, { useState, useEffect, useRef } from 'react'
import {
  FlaskConical, Play, Trophy, TrendingUp,
  Loader2, CheckCircle2, Circle, X, XCircle, Zap, BarChart2, ArrowRight
} from 'lucide-react'
import {
  LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip,
  ResponsiveContainer, BarChart, Bar, ReferenceLine
} from 'recharts'
import { botApi, errorText } from '../api'
import { PageHeader } from '../components/ui'

// Only BTC+ETH Trend lets you leave one out
const ALL_SYMBOLS = ['BTC/USDT', 'ETH/USDT']
const ALL_STRATEGIES = [
  { id: 'btc_trend', label: 'BTC+ETH Trend' },
  { id: 'trend_mix', label: 'BTC+ETH Trend Mix' },
  { id: 'donchian', label: 'Donchian Ensemble' },
  { id: 'llm_overseer', label: 'LLM Overseer' },
  { id: 'encoder', label: 'Encoder Filter' },
]
// These two trade only Bitcoin and Ethereum
const PAIR_STRATEGIES = {
  btc_trend: 'Only Bitcoin and Ethereum, half each',
  trend_mix: 'Only Bitcoin and Ethereum, half each. Combines BTC+ETH Trend with the 50-day rule',
}
// Every strategy is defined on daily candles
const TIMEFRAMES = ['1d']
// Bitcoin started in January 2009, but its first market price is from this day
const FIRST_PRICE = '2010-07-18'
const BINANCE_ERA = '2018-09-01'
const maxDaysFor = () => 8000          // the API limit; longer than any price history
const daysSinceFirstPrice = () => Math.floor((Date.now() - Date.parse(`${FIRST_PRICE}T00:00:00Z`)) / 86400000) - 1
const PERIODS = [
  { label: '1 year', days: () => 365 }, { label: '5 years', days: () => 1825 },
  { label: '10 years', days: () => 3650 }, { label: '13 years', days: () => 4745 },
  { label: 'Since Bitcoin began', days: daysSinceFirstPrice },
]
/** "13 years" or "Since Bitcoin began", like the buttons; days only for a number of days you typed yourself. */
const periodName = (period, askedDays) => {
  if (period?.start <= FIRST_PRICE) return 'Since Bitcoin began'
  const days = period?.short ? period.days : askedDays
  if (days % 365) return `${days.toLocaleString()} days`
  return days === 365 ? '1 year' : `${days / 365} years`
}
/** What a test contained: "All 4 strategies compared", "BTC+ETH Trend" */
const testName = ({ strategies, symbols, mode }) => {
  const names = strategies.map(id => (ALL_STRATEGIES.find(s => s.id === id)?.label || id)
    + (id === 'btc_trend' && symbols.length === 1 ? ` (only ${symbols[0].replace('/USDT', '')})` : ''))
  if (names.length === 1) return names[0]
  const all = names.length === ALL_STRATEGIES.length ? `All ${names.length} strategies` : names.join(', ')
  return `${all} ${mode === 'compare' ? 'compared' : 'together in one portfolio'}`
}
// The leaderboard's row for buying Bitcoin on the first day and keeping it
const HOLD = 'hold_btc'
const runName = (name) => name === HOLD ? 'Buy & hold BTC' : ALL_STRATEGIES.find(s => s.id === name)?.label || name
const percent = (value) => value == null ? '–' : `${value}%`
// Table columns that do not fit on a phone
const WIDE = 'hidden md:table-cell'

const card = { backgroundColor: 'var(--bg-surface)', border: '1px solid var(--border)' }

function MetricTile({ label, value, positive }) {
  const color = positive === undefined ? 'var(--text-primary)' : positive ? '#4ade80' : '#f87171'
  return (
    <div className="rounded-xl p-3" style={card}>
      <div className="text-[10px] uppercase tracking-wide text-slate-500">{label}</div>
      <div className="text-lg font-bold mt-0.5" style={{ color }}>{value}</div>
    </div>
  )
}

const fmtDay = (day) => new Date(`${day}T00:00:00`).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
const dayOnly = (timestamp) => String(timestamp).slice(0, 10)

const signed = (pct) => `${pct >= 0 ? '+' : ''}${pct}%`
// Very large returns read better as a multiple of the money: +2,800,000% is ×28,001
const times = (pct) => {
  const multiple = 1 + pct / 100
  return `×${multiple >= 100 ? Math.round(multiple).toLocaleString() : multiple.toPrecision(3)}`
}
const price = (value) => value?.toLocaleString('en-US', { maximumSignificantDigits: 6 })
const money = (value) => (value < 0 ? '-$' : '$') + Math.abs(value).toLocaleString(
  undefined, Math.abs(value) >= 1e6 ? { notation: 'compact', maximumFractionDigits: 2 } : undefined)

/** Growth over many years only fits a chart where each step is ten times the last. */
function logAxis(curve) {
  const values = curve.map(p => p.equity)
  const low = Math.min(...values), high = Math.max(...values)
  if (!(low > 0) || high / low < 30) return { domain: ['auto', 'auto'] }
  const from = Math.floor(Math.log10(low)), to = Math.ceil(Math.log10(high))
  const ticks = Array.from({ length: to - from + 1 }, (_, i) => 10 ** (from + i))
  return { scale: 'log', domain: [ticks[0], ticks[ticks.length - 1]], ticks }
}

/** The dates a run really covered, and what to keep in mind about the early ones. */
function TestedPeriod({ period, strategies }) {
  const noSmallMarkets = strategies.filter(s => !PAIR_STRATEGIES[s]).map(s => ALL_STRATEGIES.find(a => a.id === s)?.label)
  return (
    <div className="rounded-xl p-3 text-[12px] space-y-1" style={card}>
      <div>
        <span className="text-slate-400">Tested period: </span>
        <span className="font-semibold" style={{ color: 'var(--text-primary)' }}>
          {fmtDay(period.start)} – {fmtDay(period.end)}
        </span>
        <span className="text-slate-400"> ({periodName(period, period.requested_days)})</span>
      </div>
      {period.short && (
        <div style={{ color: '#fbbf24' }}>
          You asked for {period.requested_days.toLocaleString()} days, but{' '}
          {period.start === FIRST_PRICE
            ? `Bitcoin had no market price before ${fmtDay(FIRST_PRICE)}, so the test starts there.`
            : 'there is no earlier price history for this test.'}
        </div>
      )}
      {period.start < BINANCE_ERA && (
        <ul className="list-disc pl-4 pt-1 space-y-0.5 text-slate-400">
          {period.start < '2014-01-01' && (
            <li>
              Read the early years as history, not as a profit you could really have made. In early 2011 all Bitcoin
              trading was about $4,600 a day, and the largest exchange, Mt. Gox, collapsed in 2014 with its customers&apos; coins.
            </li>
          )}
          <li>Each trade is limited to 10% of what the whole market traded in that coin that day.</li>
          {strategies.some(s => PAIR_STRATEGIES[s]) && period.start < '2015-08-08' && (
            <li>
              Ethereum has prices since August 2015. Until then, its half of{' '}
              {strategies.filter(s => PAIR_STRATEGIES[s]).map(s => ALL_STRATEGIES.find(a => a.id === s).label).join(' and ')} stays in cash.
            </li>
          )}
          {noSmallMarkets.length > 0 && period.start < '2013-03-31' && (
            <li>
              {noSmallMarkets.join(', ')} {noSmallMarkets.length > 1 ? 'wait' : 'waits'} in cash until the end of March 2013,
              because {noSmallMarkets.length > 1 ? 'they never trade' : 'it never trades'} a market below $2 million a day.
            </li>
          )}
          <li>Prices before {fmtDay(BINANCE_ERA)} are daily closing prices from Coin Metrics, later ones are from Binance.</li>
        </ul>
      )}
    </div>
  )
}

// Runs you removed from the list, remembered in this browser. The server forgets a run by itself later.
const REMOVED_KEY = 'removed_backtests'
const loadRemoved = () => {
  try { return JSON.parse(localStorage.getItem(REMOVED_KEY)) || [] } catch { return [] }
}
const isDone = (job) => job.status === 'completed' || job.status === 'failed'

export default function Backtest() {
  const [symbols, setSymbols] = useState(ALL_SYMBOLS)
  const [coinInfo, setCoinInfo] = useState([])  // which coins each strategy can trade
  const [strategies, setStrategies] = useState(['btc_trend'])
  const [compare, setCompare] = useState(true)
  const mode = compare && strategies.length > 1 ? 'compare' : 'solo'
  const [timeframe, setTimeframe] = useState('1d')
  const [days, setDays] = useState(1825)
  const [balance, setBalance] = useState(10000)

  const [job, setJob] = useState(null)          // the test shown on the page
  const [active, setActive] = useState(null)    // the test that is running; never replaces a test you opened
  const [finished, setFinished] = useState(null) // ended while another test was open
  const [jobs, setJobs] = useState([])          // history
  const [removed, setRemoved] = useState(loadRemoved)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState(null)
  const [applied, setApplied] = useState(false)
  const [selectedRun, setSelectedRun] = useState(null) // the run shown in detail
  const pollRef = useRef(null)
  const detailRef = useRef(null)
  const resultRef = useRef(null)
  const wantedRef = useRef(null)                // the test clicked last

  const fetchJobs = async () => {
    try {
      const { data } = await botApi.getBacktestJobs()
      setJobs(data)
      return data
    } catch { return [] }
  }
  useEffect(() => {
    let left = false
    // A test goes on when you leave the page, so pick it up again
    fetchJobs().then(all => {
      const unfinished = all.find(j => !isDone(j))
      if (unfinished && !left && !pollRef.current) pollJob(unfinished.id)
    })
    return () => {
      left = true
      clearInterval(pollRef.current)
      pollRef.current = null
    }
  }, [])
  useEffect(() => {
    botApi.getStrategies().then(r => setCoinInfo(r.data.filter(s => s.picks_top))).catch(() => { /* only a hint */ })
  }, [])

  const pollJob = (jobId) => {
    clearInterval(pollRef.current)
    setRunning(true)
    const timer = pollRef.current = setInterval(async () => {
      try {
        const { data } = await botApi.getBacktestJob(jobId)
        if (timer !== pollRef.current) return
        if (!isDone(data)) { setActive(data); return }
        clearInterval(timer)
        pollRef.current = null
        setRunning(false); setActive(null)
        fetchJobs()
        if (data.status === 'failed') setError(data.error || 'The backtest failed')
        else if (wantedRef.current) setFinished(data)
        else setJob(data)
      } catch {
        if (timer !== pollRef.current) return
        clearInterval(timer)
        pollRef.current = null
        setRunning(false); setActive(null)
      }
    }, 1500)
  }

  const startBacktest = async () => {
    setError(null)
    if (!strategies.length) { setError('Choose at least one strategy'); return }
    if (strategies.includes('btc_trend') && !symbols.length) { setError('Choose BTC, ETH or both for BTC+ETH Trend'); return }
    wantedRef.current = null
    setApplied(false); setSelectedRun(null); setJob(null); setFinished(null)
    setRunning(true)
    try {
      const { data } = await botApi.runBacktest({
        symbols: symbols.length ? symbols : ALL_SYMBOLS, strategies, mode, timeframe, days: Math.min(days, maxDaysFor(timeframe)),
        initial_balance: balance,
      })
      pollJob(data.job_id)
    } catch (e) {
      setError(errorText(e, 'Failed to start backtest'))
      setRunning(false)
    }
  }

  const applyWinner = async () => {
    try {
      await botApi.applyBacktestWinner(job.id)
      setApplied(true)
    } catch (e) {
      setError(errorText(e, 'Failed to apply'))
    }
  }

  const loadJob = async (jobId) => {
    wantedRef.current = jobId
    try {
      const { data } = await botApi.getBacktestJob(jobId)
      if (wantedRef.current !== jobId) return      // another test was clicked meanwhile
      if (!isDone(data)) { wantedRef.current = null; pollJob(jobId); return }
      setError(data.status === 'failed' ? data.error || 'The backtest failed' : null)
      setSelectedRun(null); setApplied(false); setJob(data)
      setFinished(cur => cur?.id === jobId ? null : cur)
      requestAnimationFrame(() => resultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
    } catch (e) {
      setError(errorText(e, 'Could not open this test'))
    }
  }

  const removeJob = (jobId) => {
    const next = [...removed, jobId].slice(-100)
    setRemoved(next)
    try { localStorage.setItem(REMOVED_KEY, JSON.stringify(next)) } catch { /* then only until the page is reloaded */ }
    if (job?.id === jobId) { wantedRef.current = null; setJob(null) }
    if (finished?.id === jobId) setFinished(null)
  }

  const showRun = (name) => {
    setSelectedRun(name)
    detailRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })  // only moves if it is off the screen
  }

  const toggle = (list, setList, item) =>
    setList(list.includes(item) ? list.filter(x => x !== item) : [...list, item])

  const listed = jobs.filter(j => !removed.includes(j.id))
  const result = job?.result
  const shownRun = selectedRun || result?.best
  const activeReport = result?.runs[shownRun]
  // One format for all runs, so that they can be compared
  const asMultiple = result?.comparison.some(row => row.total_return_pct >= 10000)
  const fmtReturn = asMultiple ? times : signed

  return (
    <div className="p-4 md:p-6 space-y-5">
      <PageHeader
        icon={FlaskConical}
        title="Backtesting Lab"
        subtitle="Replay strategies over real market history — rank, validate, then deploy to paper trading"
      />

      {/* ── Config panel ─────────────────────────────────────── */}
      <div className="rounded-xl p-4 space-y-4" style={card}>
        <div>
          <div className="text-[12px] text-slate-400 mb-2">Choose the strategies to test. Under each one you see the coins it trades.</div>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-5 gap-3">
            {ALL_STRATEGIES.map(s => {
              const on = strategies.includes(s.id)
              const picks = coinInfo.find(c => c.id === s.id)?.picks_top
              return (
                <div key={s.id} className="rounded-lg text-[12px]"
                  style={{ backgroundColor: on ? 'rgba(34,197,94,0.08)' : 'transparent', border: `1px solid ${on ? 'rgba(34,197,94,0.4)' : 'var(--border)'}` }}>
                  <button onClick={() => toggle(strategies, setStrategies, s.id)} aria-pressed={on} className="w-full p-3 text-left">
                    <span className="flex items-center gap-2 font-semibold" style={{ color: on ? '#4ade80' : 'var(--text-secondary)' }}>
                      {on ? <CheckCircle2 size={14} /> : <Circle size={14} />} {s.label}
                    </span>
                    <span className="block mt-1 text-slate-400">
                      {PAIR_STRATEGIES[s.id] || `The ${picks ? `${picks} ` : ''}most traded coins, picked again each month`}
                    </span>
                  </button>
                  {s.id === 'btc_trend' && on && (
                    <div className="flex flex-wrap gap-x-4 gap-y-1 px-3 pb-3 text-slate-300">
                      {ALL_SYMBOLS.map(c => (
                        <label key={c} className="flex items-center gap-1.5 cursor-pointer">
                          <input type="checkbox" checked={symbols.includes(c)} onChange={() => toggle(symbols, setSymbols, c)} />
                          {c.replace('/USDT', '')}
                        </label>
                      ))}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
          {coinInfo.length > 0 && (
            <div className="text-[12px] text-slate-500 mt-3 space-y-1">
              <div>
                &quot;Most traded&quot; is picked from these {coinInfo[0].coins.length} coins:{' '}
                <span className="text-slate-400">{coinInfo[0].coins.join(', ')}</span>.
              </div>
              <div>
                Older tests also include coins that the live bot never buys, such as LUNA and FTT, which later collapsed.
                Without them, the results would look too good.
              </div>
            </div>
          )}
        </div>

        <div className="flex flex-wrap items-end gap-4">
          <div>
            <div className="text-[11px] uppercase tracking-wide text-slate-500 mb-1">Timeframe</div>
            <select value={timeframe} onChange={e => setTimeframe(e.target.value)}
              className="w-28 px-2 py-1.5 rounded-lg text-[13px] outline-none"
              style={{ backgroundColor: 'var(--bg-base)', border: '1px solid var(--border)', color: 'var(--text-primary)' }}>
              {TIMEFRAMES.map(tf => <option key={tf} value={tf}>{tf}</option>)}
            </select>
          </div>
          {[
            { label: 'Days of history', value: days, set: setDays, min: 3, max: maxDaysFor(timeframe) },
            { label: 'Initial balance $', value: balance, set: setBalance, min: 100, max: 1000000 },
          ].map(f => (
            <div key={f.label}>
              <div className="text-[11px] uppercase tracking-wide text-slate-500 mb-1">{f.label}</div>
              <input type="number" value={f.value} min={f.min} max={f.max} step={f.step || 1}
                onChange={e => f.set(Number(e.target.value))}
                className="w-28 px-2 py-1.5 rounded-lg text-[13px] outline-none"
                style={{ backgroundColor: 'var(--bg-base)', border: '1px solid var(--border)', color: 'var(--text-primary)' }} />
            </div>
          ))}
          {strategies.length > 1 && (
            <label className="flex items-center gap-2 pb-2 text-[12px] text-slate-400 cursor-pointer">
              <input type="checkbox" checked={compare} onChange={e => setCompare(e.target.checked)} />
              Compare one by one (off: all together in one portfolio)
            </label>
          )}
          <button onClick={startBacktest} disabled={running}
            className="flex items-center gap-2 px-4 py-2 rounded-lg text-[13px] font-semibold transition-all disabled:opacity-50"
            style={{ background: 'linear-gradient(135deg,#10b981,#3b82f6)', color: 'white' }}>
            {running ? <Loader2 size={14} className="animate-spin" /> : <Play size={14} />}
            {running ? 'Running…' : 'Run Backtest'}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[12px]">
          <span className="text-slate-500">Test period:</span>
          {PERIODS.map(p => (
            <button key={p.label} onClick={() => setDays(p.days())} className="px-2.5 py-1 rounded-lg font-medium"
              style={days === p.days()
                ? { backgroundColor: 'rgba(59,130,246,0.15)', border: '1px solid rgba(59,130,246,0.4)', color: '#60a5fa' }
                : { backgroundColor: 'transparent', border: '1px solid var(--border)', color: 'var(--text-muted)' }}>
              {p.label}
            </button>
          ))}
        </div>

        <div className="text-[11px] text-slate-500">
          The max drawdown limit comes from your{' '}
          <span style={{ color: 'var(--text-primary)' }}>Settings</span> page: once a run falls that far it stops
          buying, as live trading would. You can test every strategy over any period, back to Bitcoin&apos;s first market price in July 2010.
          LLM Overseer&apos;s models came out in 2025 and 2026 and may already know the past, so its results may flatter it, and it cannot win the trophy yet.
        </div>

        {error && (
          <div className="flex items-center gap-2 text-[12px] text-red-400">
            <XCircle size={14} /> {error}
          </div>
        )}
        {active && (
          <div className="space-y-1">
            <div className="text-[11px] text-slate-500 capitalize">{active.status?.replace('_', ' ')}…</div>
            <div className="h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: 'var(--bg-base)' }}>
              <div className="h-full rounded-full transition-all"
                style={{ width: `${(active.progress || 0) * 100}%`, background: 'linear-gradient(90deg,#10b981,#3b82f6)' }} />
            </div>
          </div>
        )}
        {finished && (
          <div className="flex flex-wrap items-center gap-3 text-[12px]" style={{ color: '#4ade80' }}>
            <span className="flex items-center gap-2"><CheckCircle2 size={14} /> Your new test is finished.</span>
            <button onClick={() => loadJob(finished.id)} className="px-2.5 py-1 rounded-lg font-medium"
              style={{ backgroundColor: 'rgba(34,197,94,0.15)', border: '1px solid rgba(34,197,94,0.4)' }}>
              Show the results
            </button>
          </div>
        )}
      </div>

      <div ref={resultRef} className="!mt-0" />
      {job?.period && <TestedPeriod period={job.period} strategies={job.config?.strategies || []} />}

      {/* ── Leaderboard ──────────────────────────────────────── */}
      {result && (
        <div className="rounded-xl p-4" style={card}>
          <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div className="flex items-center gap-2">
              <Trophy size={15} color="#facc15" />
              <span className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>Strategy Leaderboard</span>
            </div>
            <button onClick={applyWinner} disabled={applied}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-[12px] font-semibold disabled:opacity-60"
              style={{ backgroundColor: 'rgba(34,197,94,0.15)', border: '1px solid rgba(34,197,94,0.4)', color: '#4ade80' }}>
              {applied ? <CheckCircle2 size={13} /> : <Zap size={13} />}
              {applied ? 'Applied to Paper Trading'
                : `${result.winner === result.best ? 'Deploy Winner' : 'Deploy best strategy'} (${runName(result.best)})`}
            </button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-[12px]">
              <thead>
                <tr className="text-slate-500 text-left">
                  {[['#'], ['Configuration'], [asMultiple ? 'Return (× your money)' : 'Return %'], ['Coins', WIDE], ['Win Rate', WIDE],
                    ['Trades', WIDE], ['Sharpe', WIDE], ['Max DD %'], ['Profit Factor', WIDE], ['']].map(([h, wide = '']) => (
                    <th key={h} className={`py-2 pr-2 md:pr-4 font-medium ${wide}`}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {result.comparison.map((row, i) => (
                  <tr key={row.name} onClick={() => showRun(row.name)} className="border-t cursor-pointer" style={{ borderColor: 'rgba(100,116,139,0.1)' }}>
                    <td className="py-2 pr-2 md:pr-4">{row.name === result.winner ? '🏆' : i + 1}</td>
                    <td className="py-2 pr-2 md:pr-4 font-semibold capitalize" style={{ color: 'var(--text-primary)' }}>
                      {runName(row.name)}
                      {row.name === HOLD && <div className="text-[10px] font-normal normal-case text-slate-500">bought on the first day and kept</div>}
                      {row.halted_on && <div className="text-[10px] font-normal normal-case" style={{ color: '#fbbf24' }}>stopped buying {fmtDay(row.halted_on)}</div>}
                    </td>
                    <td className="py-2 pr-2 md:pr-4 font-bold" style={{ color: row.total_return_pct >= 0 ? '#4ade80' : '#f87171' }}>
                      {fmtReturn(row.total_return_pct)}
                    </td>
                    <td className={`py-2 pr-2 md:pr-4 ${WIDE}`}>{row.coins}</td>
                    <td className={`py-2 pr-2 md:pr-4 ${WIDE}`}>{percent(row.win_rate)}</td>
                    <td className={`py-2 pr-2 md:pr-4 ${WIDE}`}>{row.total_trades}</td>
                    <td className={`py-2 pr-2 md:pr-4 ${WIDE}`}>{row.sharpe_ratio}</td>
                    <td className="py-2 pr-2 md:pr-4 text-red-400">{row.max_drawdown_pct}%</td>
                    <td className={`py-2 pr-2 md:pr-4 ${WIDE}`}>{row.name === HOLD ? '–' : row.profit_factor ?? '∞'}</td>
                    <td className="py-2">
                      <button className="flex items-center gap-1 text-[11px]" style={{ color: '#60a5fa' }}>
                        <span className="max-[359px]:hidden">Detail</span> <ArrowRight size={11} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {result.winner === HOLD && (
            <div className="text-[11px] mt-2 text-slate-400">
              Buy &amp; hold wins this period. Its largest drop was {Math.abs(result.runs[HOLD].metrics.max_drawdown_pct)}%,
              against {Math.abs(result.runs[result.best].metrics.max_drawdown_pct)}% for {runName(result.best)}. The bot has no
              buy-and-hold mode, so the button deploys the best strategy.
            </div>
          )}
          {result.winner !== result.comparison[0].name && (
            <div className="text-[11px] mt-2" style={{ color: '#fbbf24' }}>
              The highest return does not get the trophy here: its AI models may already know this period.
            </div>
          )}
        </div>
      )}

      {/* ── Single run report ────────────────────────────────── */}
      {activeReport && (
        <>
          <div ref={detailRef} className="space-y-5">
            <div className="text-[12px] text-slate-500 capitalize">
              Detail view: <span className="font-semibold" style={{ color: 'var(--text-primary)' }}>{runName(shownRun)}</span>
            </div>
            {activeReport.metrics.halted_on && (
              <div className="text-[12px]" style={{ color: '#fbbf24' }}>
                This run reached your max drawdown limit on {fmtDay(activeReport.metrics.halted_on)} and stopped buying. Raise the
                limit on the Settings page to see how it would have gone on.
              </div>
            )}
            <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-3">
              <MetricTile label="Final Equity" value={money(activeReport.metrics.final_equity)} />
              <MetricTile label="Total Return" value={fmtReturn(activeReport.metrics.total_return_pct)} positive={activeReport.metrics.total_return_pct >= 0} />
              <MetricTile label="Win Rate" value={percent(activeReport.metrics.win_rate)}
                positive={shownRun === HOLD ? undefined : activeReport.metrics.win_rate >= 50} />
              <MetricTile label="Sharpe" value={activeReport.metrics.sharpe_ratio} positive={activeReport.metrics.sharpe_ratio > 1} />
              <MetricTile label="Max Drawdown" value={`${activeReport.metrics.max_drawdown_pct}%`} positive={false} />
              <MetricTile label="Trades / Fees" value={`${activeReport.metrics.total_trades} / ${money(activeReport.metrics.total_fees)}`} />
            </div>
          </div>

          {/* Equity curve */}
          <div className="rounded-xl p-4" style={card}>
            <div className="flex items-center gap-2 mb-3">
              <TrendingUp size={15} color="#4ade80" />
              <span className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>Equity Curve</span>
              {logAxis(activeReport.equity_curve).scale && <span className="text-[11px] text-slate-500">each step is ten times the last</span>}
            </div>
            <ResponsiveContainer width="100%" height={260}>
              <LineChart data={activeReport.equity_curve}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(100,116,139,0.1)" />
                <XAxis dataKey="timestamp" tickFormatter={dayOnly} tick={{ fontSize: 10, fill: '#64748b' }} minTickGap={60} />
                <YAxis {...logAxis(activeReport.equity_curve)} tickFormatter={money} tick={{ fontSize: 10, fill: '#64748b' }} width={70} />
                <Tooltip labelFormatter={dayOnly} formatter={money} contentStyle={{ backgroundColor: '#0f172a', border: '1px solid rgba(100,116,139,0.3)', borderRadius: 8, fontSize: 12 }} />
                <ReferenceLine y={activeReport.config.initial_balance} stroke="#64748b" strokeDasharray="4 4" />
                <Line type="monotone" dataKey="equity" stroke="#4ade80" strokeWidth={1.5} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>

          {activeReport.coin_breakdown?.length > 0 && (
            <div className="rounded-xl p-4" style={card}>
              <div className="text-[13px] font-semibold mb-3" style={{ color: 'var(--text-primary)' }}>
                Profit by Coin <span className="text-slate-500 font-normal">({activeReport.coin_breakdown.length} coins traded)</span>
              </div>
              <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-2 text-[12px]">
                {activeReport.coin_breakdown.map(c => (
                  <div key={c.coin} className="flex justify-between gap-2 rounded-lg px-2 py-1.5" style={{ backgroundColor: 'var(--bg-base)' }}
                    title={`${c.trades} trades`}>
                    <span style={{ color: 'var(--text-primary)' }}>{c.coin}</span>
                    <span style={{ color: c.total_pnl >= 0 ? '#4ade80' : '#f87171' }}>{money(Math.round(c.total_pnl))}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="grid grid-cols-1 gap-4">
            {/* Per-strategy PnL */}
            <div className="rounded-xl p-4" style={card}>
              <div className="flex items-center gap-2 mb-3">
                <BarChart2 size={15} color="#c084fc" />
                <span className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>PnL by Strategy</span>
              </div>
              <ResponsiveContainer width="100%" height={200}>
                <BarChart data={activeReport.strategy_breakdown}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(100,116,139,0.1)" />
                  <XAxis dataKey="strategy" tick={{ fontSize: 10, fill: '#64748b' }} />
                  <YAxis tickFormatter={money} tick={{ fontSize: 10, fill: '#64748b' }} width={70} />
                  <Tooltip contentStyle={{ backgroundColor: '#0f172a', border: '1px solid rgba(100,116,139,0.3)', borderRadius: 8, fontSize: 12 }} />
                  <Bar dataKey="total_pnl" fill="#60a5fa" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
              <div className="mt-2 space-y-1">
                {activeReport.strategy_breakdown.map(s => (
                  <div key={s.strategy} className="flex flex-wrap justify-between gap-x-3 text-[11px]">
                    <span className="text-slate-400">{s.strategy}</span>
                    <span className="ml-auto">
                      <span className="text-slate-500 mr-3">{s.trades} trades · {s.win_rate}% WR</span>
                      <span style={{ color: s.total_pnl >= 0 ? '#4ade80' : '#f87171' }}>{money(s.total_pnl)}</span>
                    </span>
                  </div>
                ))}
              </div>
            </div>

          </div>

          {/* Trade log */}
          <div className="rounded-xl p-4" style={card}>
            <div className="text-[13px] font-semibold mb-3" style={{ color: 'var(--text-primary)' }}>
              Trade Log <span className="text-slate-500 font-normal">(last {activeReport.trades.length})</span>
            </div>
            <div className="overflow-x-auto max-h-80 overflow-y-auto">
              <table className="w-full text-[11px] stacked">
                <thead className="sticky top-0" style={{ backgroundColor: 'var(--bg-surface)' }}>
                  <tr className="text-slate-500 text-left">
                    {[['Symbol'], ['Side', WIDE], ['Strategy', WIDE], ['Entry'], ['Exit'], ['PnL'], ['Reason', WIDE], ['Opened']].map(([h, wide = '']) => (
                      <th key={h} className={`py-1.5 pr-3 font-medium ${wide}`}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {activeReport.trades.slice().reverse().map((t, i) => (
                    <tr key={i} className="border-t max-md:px-0 max-md:py-2" style={{ borderColor: 'rgba(100,116,139,0.08)' }}>
                      <td className="py-1.5 pr-3 order-first col-span-3">{t.symbol}</td>
                      <td className={`py-1.5 pr-3 ${WIDE}`} style={{ color: t.side === 'BUY' ? '#4ade80' : '#f87171' }}>{t.side}</td>
                      <td className={`py-1.5 pr-3 text-slate-400 ${WIDE}`}>{t.strategy}</td>
                      <td data-label="Entry" className="py-1.5 pr-3">{price(t.entry_price)}</td>
                      <td data-label="Exit" className="py-1.5 pr-3">{price(t.exit_price)}</td>
                      <td className="py-1.5 pr-3 order-first col-span-3 max-md:text-right font-semibold" style={{ color: t.pnl >= 0 ? '#4ade80' : '#f87171' }}>
                        {t.pnl >= 0 ? '+' : ''}{money(Math.round(t.pnl * 100) / 100)}
                      </td>
                      <td className={`py-1.5 pr-3 text-slate-500 ${WIDE}`}>{t.exit_reason}</td>
                      <td data-label="Opened" className="py-1.5 max-md:text-right text-slate-500 whitespace-nowrap">{dayOnly(t.opened_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}

      {/* ── Job history ──────────────────────────────────────── */}
      {listed.length > 0 && (
        <div className="rounded-xl p-4" style={card}>
          <div className="text-[13px] font-semibold mb-3" style={{ color: 'var(--text-primary)' }}>Previous Runs</div>
          <div className="space-y-1.5">
            {listed.map(j => (
              <div key={j.id} className="flex items-center rounded-lg"
                style={{ backgroundColor: 'var(--bg-base)', border: `1px solid ${j.id === job?.id ? 'rgba(59,130,246,0.4)' : 'transparent'}` }}>
              <button onClick={() => loadJob(j.id)}
                className="flex-1 min-w-0 flex flex-wrap items-center justify-between gap-x-3 p-2 text-left transition-all hover:opacity-80">
                <div className="flex items-center gap-2 text-[12px]">
                  {j.status === 'completed' ? <CheckCircle2 size={13} className="flex-shrink-0" color="#4ade80" />
                    : j.status === 'failed' ? <XCircle size={13} className="flex-shrink-0" color="#f87171" />
                    : <Loader2 size={13} className="flex-shrink-0 animate-spin" color="#60a5fa" />}
                  <span>
                    <span className="font-medium mr-2" style={{ color: 'var(--text-primary)' }}>{testName(j.config)}</span>
                    <span className="text-slate-500 whitespace-nowrap">{periodName(j.period, j.config.days)}</span>
                  </span>
                </div>
                <span className="text-[10px] text-slate-600">{new Date(j.started_at).toLocaleString()}</span>
              </button>
              {isDone(j) && (
                <button onClick={() => removeJob(j.id)} title="Remove from the list" aria-label={`Remove ${testName(j.config)}, ${periodName(j.period, j.config.days)}`}
                  className="p-2.5 text-slate-500 hover:text-red-400 transition-colors">
                  <X size={13} />
                </button>
              )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}
