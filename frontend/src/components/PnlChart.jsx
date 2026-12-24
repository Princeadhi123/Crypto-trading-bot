import React, { memo } from 'react'
import { BarChart2 } from 'lucide-react'
import { AreaChart, Area, XAxis, YAxis, CartesianGrid, ReferenceLine, Tooltip, ResponsiveContainer } from 'recharts'
import { EmptyState, Skeleton, fmtCurrency, fmtDayShort, profitColor } from './ui'

function DayTooltip({ active, payload }) {
  if (!active || !payload?.length) return null
  const { date, pnl, cumulative_pnl: total } = payload[0].payload
  return (
    <div style={{ background: 'var(--bg-card)', border: '1px solid var(--border)', borderRadius: 8, padding: '8px 12px', fontSize: 12 }}>
      <p className="text-muted mb-1">{fmtDayShort(date)}</p>
      <p style={{ color: 'var(--text-secondary)' }}>This day: <b style={{ color: profitColor(pnl) }}>{fmtCurrency(pnl, { sign: true })}</b></p>
      <p style={{ color: 'var(--text-secondary)' }}>In total: <b style={{ color: profitColor(total) }}>{fmtCurrency(total, { sign: true })}</b></p>
    </div>
  )
}

/** The results of all closed trades, added up day by day. `days` comes from /api/analytics/pnl-chart, null while it loads. */
function PnlChart({ days, height }) {
  if (!days) return <Skeleton h={height} />
  if (!days.length) return <EmptyState icon={BarChart2} title="No closed trades yet" description="The result appears here once the bot has sold something" />
  const color = profitColor(days.at(-1).cumulative_pnl)
  const tick = { fontSize: 10, fill: 'var(--text-muted)' }
  return (
    <ResponsiveContainer width="100%" height={height}>
      <AreaChart data={days} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
        <defs>
          <linearGradient id="pnl-fill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor={color} stopOpacity={0.25} />
            <stop offset="100%" stopColor={color} stopOpacity={0} />
          </linearGradient>
        </defs>
        <CartesianGrid strokeDasharray="2 4" />
        <XAxis dataKey="date" tick={tick} tickFormatter={fmtDayShort} axisLine={false} tickLine={false} minTickGap={24} />
        <YAxis tick={tick} tickFormatter={v => fmtCurrency(v, { decimals: Number.isInteger(v) ? 0 : 2 })} axisLine={false} tickLine={false} width={56} />
        <ReferenceLine y={0} stroke="rgba(255,255,255,0.18)" />
        <Tooltip content={<DayTooltip />} />
        <Area type="linear" dataKey="cumulative_pnl" stroke={color} fill="url(#pnl-fill)" strokeWidth={2} dot={false}
          activeDot={{ r: 4, fill: color, strokeWidth: 0 }} isAnimationActive={false} />
      </AreaChart>
    </ResponsiveContainer>
  )
}

export default memo(PnlChart)
