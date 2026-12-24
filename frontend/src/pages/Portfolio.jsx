import React from 'react'
import { AlertTriangle, DollarSign } from 'lucide-react'
import { botApi } from '../api'
import { useData } from '../hooks'
import PnlChart from '../components/PnlChart'
import { InfoRow, PageHeader, ResultCard, Skeleton, StatCard, coinName, fmtCurrency, profitColor } from '../components/ui'

function MeterBar({ label, value, text, share, color }) {
  return (
    <div>
      <div className="flex justify-between mb-1.5 text-[12px]">
        <span className="text-muted">{label}</span>
        <span className="font-semibold mono" style={{ color }}>{value == null ? '—' : text}</span>
      </div>
      <div className="h-1.5 rounded-full overflow-hidden" style={{ background: 'rgba(255,255,255,0.06)' }}>
        <div className="h-full rounded-full transition-all duration-700" style={{ width: `${Math.min(share || 0, 100)}%`, background: color }} />
      </div>
    </div>
  )
}

/** Free cash, then every coin, the largest first */
function Allocation({ overview }) {
  const coins = overview.positions.map(p => ({ name: coinName(p.symbol), value: p.quantity * p.current_price }))
  const rows = [{ name: 'Free cash', value: overview.available_balance }, ...coins.sort((a, b) => b.value - a.value)]
  return (
    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2 text-[12px]">
      {rows.map(({ name, value }) => (
        <div key={name} className="flex items-center gap-3 rounded-lg px-3 py-2" style={{ background: 'var(--bg-elevated)' }}>
          <span className="font-medium" style={{ color: 'var(--text-primary)' }}>{name}</span>
          <span className="ml-auto mono" style={{ color: 'var(--text-secondary)' }}>{fmtCurrency(value)}</span>
          <span className="mono text-right text-muted" style={{ width: 42 }}>{(value / overview.total_equity * 100 || 0).toFixed(1)}%</span>
        </div>
      ))}
    </div>
  )
}

export default function Portfolio({ overview }) {
  const { data, loading, refresh } = useData(async () => {
    const [summary, chart] = await Promise.all([botApi.getSummary(), botApi.getPnlChart(30)])
    return { summary, chart }
  }, [overview?.trades_version])
  const summary = data?.summary
  const winRate = summary?.win_rate
  const drawdown = overview?.current_drawdown
  const limitUsed = drawdown / overview?.max_drawdown_percent * 100

  return (
    <div className="p-4 md:p-6 space-y-5 animate-fade-in">
      <PageHeader title="Portfolio" subtitle="Performance analytics and risk metrics" onRefresh={refresh} loading={loading} />

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 md:gap-4">
        <StatCard title="Portfolio Value" value={fmtCurrency(overview?.total_equity)} icon={DollarSign} />
        <ResultCard title="Realized P&L" value={overview?.realized_pnl} />
        <ResultCard title="Realized Today" value={summary?.realized_today} />
        <ResultCard title="Realized, 7 Days" value={summary?.realized_7_days} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="lg:col-span-2 card">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>Realized P&L</h2>
            <span className="text-[11px] text-muted">Last 30 days</span>
          </div>
          <PnlChart days={data?.chart} height={262} />
        </div>

        <div className="card space-y-5">
          <h2 className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>Risk Metrics</h2>
          <div className="space-y-4">
            <MeterBar label="Win rate" value={winRate} text={`${winRate?.toFixed(1)}%`} share={winRate} color={winRate >= 50 ? '#10b981' : '#ef4444'} />
            <MeterBar label="Drawdown, and its limit" value={drawdown} text={`${drawdown?.toFixed(1)}% of ${overview?.max_drawdown_percent}%`} share={limitUsed}
              color={limitUsed < 50 ? '#10b981' : limitUsed < 80 ? '#f59e0b' : '#ef4444'} />
          </div>
          <div className="space-y-0.5">
            <InfoRow label="Unrealized P&L" value={fmtCurrency(overview?.unrealized_pnl, { sign: true })} valueColor={profitColor(overview?.unrealized_pnl)} />
            <InfoRow label="Profit factor" value={summary?.profit_factor == null ? '—' : `${summary.profit_factor.toFixed(2)}×`} />
            <InfoRow label="Closed trades" value={summary?.closed_trades ?? '—'} />
            <InfoRow label="Won / lost" value={summary ? `${summary.wins} / ${summary.losses}` : '—'} />
          </div>
        </div>
      </div>

      <div className="card">
        <h2 className="text-[13px] font-semibold mb-4" style={{ color: 'var(--text-primary)' }}>Where the Money Is</h2>
        {overview ? <Allocation overview={overview} /> : <Skeleton h={80} />}
      </div>

      <div
        className="flex items-start gap-3 p-4 rounded-xl text-[12px]"
        style={{ background: 'rgba(239,68,68,0.04)', border: '1px solid rgba(239,68,68,0.12)' }}
      >
        <AlertTriangle size={13} style={{ color: '#f87171', flexShrink: 0, marginTop: 1 }} />
        <span style={{ color: '#94a3b8', lineHeight: 1.6 }}>
          <strong style={{ color: '#f87171' }}>Risk Disclaimer:</strong> Crypto trading involves substantial risk. Past performance does not guarantee future results. Never invest more than you can afford to lose.
        </span>
      </div>
    </div>
  )
}
