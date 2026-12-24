import React, { useState } from 'react'
import { Activity, AlertTriangle, DollarSign, History, Play, RefreshCw, Square, Target, X } from 'lucide-react'
import { botApi, errorText } from '../api'
import { useData } from '../hooks'
import PnlChart from '../components/PnlChart'
import {
  EmptyState, Notice, ResultCard, Skeleton, StatCard,
  coinName, exitReason, fmtCurrency, fmtPct, fmtPrice, fmtTime, isLoss, nextRound, profitColor, strategyLabel
} from '../components/ui'

const Heading = ({ children, note }) => (
  <div className="flex items-center justify-between mb-4">
    <h2 className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>{children}</h2>
    {note && <span className="text-[11px] text-muted">{note}</span>}
  </div>
)

const Label = ({ name, children }) => (
  <div>{name} <div className="font-medium mono mt-0.5" style={{ color: 'var(--text-primary)' }}>{children}</div></div>
)

function Position({ position, onSell, busy }) {
  const result = isLoss(position.unrealized_pnl) ? 'pnl-negative' : 'pnl-positive'
  return (
    <div className="rounded-xl p-3" title={position.strategy}
      style={{ background: 'var(--bg-elevated)', border: `1px solid ${profitColor(position.unrealized_pnl)}26` }}>
      <div className="flex items-center justify-between mb-2.5">
        <span className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>{position.symbol}</span>
        <div className="flex items-center gap-2">
          <div className="text-right">
            <div className={`text-[14px] font-bold mono ${result}`}>{fmtCurrency(position.unrealized_pnl, { sign: true })}</div>
            <div className={`text-[11px] ${result}`}>{fmtPct(position.unrealized_pnl_percent)}</div>
          </div>
          <button onClick={onSell} disabled={busy} title="Sell now" aria-label={`Sell ${position.symbol} now`}
            className="p-1.5 rounded-lg transition-all hover:bg-red-500/10 disabled:opacity-50" style={{ color: '#f87171' }}>
            <X size={16} />
          </button>
        </div>
      </div>
      <div className="grid grid-cols-3 gap-2 text-[11px] text-muted">
        <Label name="Entry">{fmtPrice(position.entry_price)}</Label>
        <Label name="Current">{fmtPrice(position.current_price)}</Label>
        <Label name="Value">{fmtCurrency(position.quantity * position.current_price)}</Label>
      </div>
      <div className="mt-2.5 text-[10px] text-muted">
        Emergency stop at <span style={{ color: '#f87171' }}>{fmtPrice(position.stop_loss_price)}</span>, otherwise sold when its trend ends
      </div>
    </div>
  )
}

function RecentTrade({ trade }) {
  const sold = trade.status === 'closed'
  return (
    <div className="flex items-center gap-3 py-2.5" style={{ borderBottom: '1px solid var(--border)' }}>
      <span className={`badge ${sold ? 'badge-sell' : 'badge-buy'} flex-shrink-0`}>{sold ? 'Sold' : 'Bought'}</span>
      <div className="flex-1 min-w-0">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>{trade.symbol}</span>
          {sold && (
            <span className={`text-[12px] mono ${isLoss(trade.profit_loss) ? 'pnl-negative' : 'pnl-positive'}`}>
              {fmtCurrency(trade.profit_loss, { sign: true })}
            </span>
          )}
        </div>
        <div className="flex items-center justify-between gap-2 mt-0.5 text-[11px] text-muted">
          <span className="mono">{fmtPrice(sold ? trade.exit_price : trade.entry_price)}</span>
          <span className="truncate" title={trade.strategy}>
            {sold ? exitReason(trade.exit_reason) : strategyLabel(trade.strategy)} · {fmtTime(sold ? trade.closed_at : trade.opened_at)}
          </span>
        </div>
      </div>
    </div>
  )
}

export default function Dashboard({ overview, refresh }) {
  const [busy, setBusy] = useState(null)          // the action in progress: 'start', 'stop', 'reset', 'all' or a coin
  const [message, setMessage] = useState('')
  const { data, loading, refresh: reload } = useData(async () => {
    const [summary, chart, trades] = await Promise.all([
      botApi.getSummary(), botApi.getPnlChart(7), botApi.getTrades({ limit: 8 })])
    return { summary, chart, trades }
  }, [overview?.trades_version])

  const running = overview?.is_running
  const positions = overview?.positions || []
  const summary = data?.summary

  /** Ask first, then do it, and show what went wrong */
  const act = async (name, question, request) => {
    if (question && !window.confirm(question)) return
    setBusy(name)
    setMessage('')
    try {
      const { unsold } = await request()
      if (unsold?.length) setMessage(`The bot has stopped, but could not sell ${unsold.map(coinName).join(', ')}. Try "Sell all" in a minute.`)
    } catch (error) {
      setMessage(errorText(error, 'No answer from the bot yet. It may still be working on it, so look here again in a minute.'))
    }
    await refresh()
    setBusy(null)
  }

  const start = () => act('start', overview.paper_trading ? null
    : 'Start trading with REAL money?\n\nThe bot buys and sells on the exchange with your own funds.', botApi.startBot)
  const stop = () => act('stop', 'Stop the bot?\n\n'
    + (positions.length ? `It sells all ${positions.length} coins at the current price, and` : 'It')
    + ' does not trade again until you press Start Bot.', botApi.stopBot)
  const sell = (symbol) => act(symbol, `Sell ${coinName(symbol)} at the current price?\n\n`
    + `The bot can buy it again after ${nextRound()}, if its strategies still want it.`, () => botApi.sellCoin(symbol))
  const sellAll = () => act('all', `Sell all ${positions.length} coins at the current price?\n\n`
    + (running ? `The bot goes on, and can buy them again after ${nextRound()}. To end trading, press Stop Bot instead.` : 'The bot is stopped, so it buys nothing new.'),
  botApi.sellAll)
  const reset = () => act('reset', 'Reset the drawdown limit?\n\n'
    + 'From now on, losses are measured from the current account value, and the bot can buy again right away.', botApi.resetDrawdown)

  return (
    <div className="p-4 md:p-6 space-y-5 animate-fade-in">

      {/* ── Header ─────────────────────────────────────────────── */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[18px] font-bold tracking-tight" style={{ color: 'var(--text-primary)' }}>
            Trading Dashboard
          </h1>
          <div className="flex items-center gap-2 mt-1">
            {!overview ? <span className="badge badge-closed">Loading…</span>
              : overview.paper_trading ? <span className="badge badge-paper">Paper Trading</span>
              : <span className="badge badge-live">⚡ Live Trading</span>}
            {running && (
              <div className="flex items-center gap-2 pl-1">
                <div className="live-dot" />
                <span className="text-[11px] font-medium" style={{ color: '#34d399' }}>Active</span>
              </div>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button className="btn-ghost" onClick={reload} disabled={loading} aria-label="Refresh">
            <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
            <span className="hidden sm:inline">Refresh</span>
          </button>
          <button onClick={running ? stop : start} disabled={!overview || busy !== null} className={running ? 'btn-danger' : 'btn-primary'}>
            {running ? <Square size={12} /> : <Play size={12} />}
            {busy === 'stop' ? 'Stopping…' : busy === 'start' ? 'Starting…' : running ? 'Stop Bot' : 'Start Bot'}
          </button>
        </div>
      </div>

      {message && <Notice tone="red">{message}</Notice>}
      {overview?.problem && <Notice>{overview.problem} The bot keeps trying.</Notice>}

      {overview?.circuit_breaker_active && (
        <Notice tone="red" action={
          <button onClick={reset} disabled={busy !== null} className="btn-danger whitespace-nowrap">
            {busy === 'reset' ? 'Resetting…' : 'Reset and buy again'}
          </button>
        }>
          <strong>Drawdown limit reached.</strong> The account fell {overview.max_drawdown_percent}% or more from its highest value, so the
          bot buys nothing until you reset the limit. Coins it still holds are sold by their usual rules.
        </Notice>
      )}

      {overview?.paper_trading && (
        <Notice><strong>Paper Trading Mode</strong> — Simulated balance only. No real funds at risk.</Notice>
      )}

      {/* ── Stat row ────────────────────────────────────────────── */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 md:gap-4">
        <StatCard className="col-span-2 lg:col-span-1" title="Portfolio Value" value={fmtCurrency(overview?.total_equity)}
          subtitle={`${fmtCurrency(overview?.available_balance)} of it in cash`} icon={DollarSign} />
        <ResultCard title="Unrealized P&L" value={overview?.unrealized_pnl} subtitle="Of the coins it holds" />
        <ResultCard title="Realized P&L" value={overview?.realized_pnl} subtitle="Of the coins it has sold" />
        <StatCard title="Open Positions" value={overview ? positions.length : '—'} subtitle="Coins held now" icon={Activity} accentColor="#3b82f6" />
        <StatCard title="Win Rate" value={summary?.win_rate == null ? '—' : `${summary.win_rate.toFixed(1)}%`}
          subtitle={summary?.closed_trades ? `${summary.wins} won, ${summary.losses} lost` : 'No closed trades yet'} icon={Target}
          accentColor={summary?.win_rate == null ? '#94a3b8' : summary.win_rate >= 50 ? '#10b981' : '#ef4444'} />
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 md:gap-4">
        <StatCard title="Closed Trades" value={summary?.closed_trades.toLocaleString('en-US') ?? '—'} icon={History} accentColor="#3b82f6" />
        <ResultCard title="Realized Today" value={summary?.realized_today} subtitle="Since 00:00 UTC" />
        <StatCard title="Profit Factor" value={summary?.profit_factor == null ? '—' : `${summary.profit_factor.toFixed(2)}×`}
          subtitle="Gains divided by losses" icon={Target} accentColor="#8b5cf6" />
        <StatCard title="Drawdown" value={overview ? `${overview.current_drawdown.toFixed(1)}%` : '—'}
          subtitle={`Below its highest value. Limit: ${overview?.max_drawdown_percent ?? '—'}%`} icon={AlertTriangle} accentColor="#f59e0b" />
      </div>

      {/* ── Chart + Prices ──────────────────────────────────────── */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="lg:col-span-2 card">
          <Heading note="Last 7 days">Realized P&L</Heading>
          <PnlChart days={data?.chart} height={258} />
        </div>

        <div className="card">
          <Heading>Market Prices</Heading>
          {Object.entries(overview?.prices || {}).map(([symbol, price]) => (
            <div key={symbol} className="flex items-center justify-between py-2.5" style={{ borderBottom: '1px solid var(--border)' }}>
              <div className="flex items-center gap-2">
                <div className="w-6 h-6 rounded-lg flex items-center justify-center text-[9px] font-bold"
                  style={{ background: 'rgba(16,185,129,0.1)', color: '#10b981' }}>
                  {symbol.slice(0, 2)}
                </div>
                <span className="text-[13px] font-medium" style={{ color: 'var(--text-secondary)' }}>{coinName(symbol)}</span>
              </div>
              <span className="text-[13px] font-semibold mono"
                style={{ color: { up: '#10b981', down: '#ef4444' }[overview.trends[symbol]] || 'var(--text-primary)' }}>
                {fmtPrice(price)}
              </span>
            </div>
          ))}
          {!Object.keys(overview?.prices || {}).length && <p className="text-[12px] text-center py-6 text-muted">Waiting for prices…</p>}
        </div>
      </div>

      {/* ── Positions + Trades ──────────────────────────────────── */}
      <div className="card">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>Open Positions</h2>
          {positions.length > 0 && (
            <button onClick={sellAll} disabled={busy !== null} className="px-3 py-1.5 rounded-lg text-xs font-medium transition-all disabled:opacity-50"
              style={{ backgroundColor: 'rgba(239,68,68,0.1)', color: '#f87171', border: '1px solid rgba(239,68,68,0.2)' }}>
              {busy === 'all' ? 'Selling…' : 'Sell all'}
            </button>
          )}
        </div>
        {!overview ? <Skeleton h={120} /> : positions.length ? (
          <div className="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-3">
            {positions.map(p => <Position key={p.symbol} position={p} onSell={() => sell(p.symbol)} busy={busy !== null} />)}
          </div>
        ) : (
          <EmptyState icon={Activity} title="No open positions"
            description={running ? 'The bot buys when one of its strategies sees a rising trend' : 'Press Start Bot to begin'} />
        )}
      </div>

      <div className="card">
        <Heading>Recent Trades</Heading>
        {!data ? <Skeleton h={120} /> : data.trades.length ? data.trades.map(t => <RecentTrade key={t.id} trade={t} />)
          : <EmptyState icon={History} title="No trades yet" description="Purchases and sales appear here" />}
      </div>

    </div>
  )
}
