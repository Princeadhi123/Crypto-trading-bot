import React from 'react'
import { AlertTriangle, RefreshCw, TrendingUp, TrendingDown } from 'lucide-react'

// ─── Formatters ────────────────────────────────────────────────
const DASH = '—'

/** Half a cent below zero shows as $0.00, so it counts as zero */
export const isLoss = (value) => Number(value.toFixed(2)) < 0

/** $1,234.50, -$3.20; with `sign` also +$1.00 */
export function fmtCurrency(value, { sign = false, decimals = 2 } = {}) {
  if (value === null || value === undefined) return DASH
  const rounded = Number(value.toFixed(decimals))
  const text = Math.abs(rounded).toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })
  return `${rounded < 0 ? '-' : sign ? '+' : ''}$${text}`
}

export function fmtPct(value) {
  if (value === null || value === undefined) return DASH
  return `${isLoss(value) ? '-' : '+'}${Math.abs(value).toFixed(2)}%`
}

/** Cheap coins need more digits: $97,120.55, $2.1834, $0.000004123 */
export function fmtPrice(value) {
  if (!value) return DASH
  const digits = value >= 1000 ? 2 : 4
  return '$' + value.toLocaleString('en-US', value >= 1
    ? { minimumFractionDigits: digits, maximumFractionDigits: digits }
    : { minimumSignificantDigits: 4, maximumSignificantDigits: 4 })
}

/** Coin amounts: 0.07011 BTC, but 44,003,597 PEPE */
export function fmtQty(value) {
  return value >= 100000 ? Math.round(value).toLocaleString('en-US') : Number(value).toFixed(5)
}

/** "24 Dec, 02:00" in the viewer's own time */
export const fmtTime = (iso) => new Date(iso).toLocaleString([], { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })

/** "24 Dec" for the day 2026-12-24 */
export const fmtDayShort = (day) => new Date(`${day}T00:00:00`).toLocaleDateString([], { day: 'numeric', month: 'short' })

/** When the next daily round starts, in the viewer's own time: "02:00" in Finland */
export const nextRound = () => {
  const midnight = new Date()
  midnight.setUTCHours(24, 0, 0, 0)
  return midnight.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

export const coinName = (symbol) => symbol.replace('/USDT', '')

/** Several strategies trading as one portfolio are stored as "A + B + C". */
export const strategyLabel = (name) => {
  const parts = (name || '').split(' + ')
  return parts.length > 1 ? `${parts.length} strategies combined` : parts[0]
}

const EXIT_REASONS = {
  rebalance: 'made smaller', signal_exit: 'its trend ended', strategy_change: 'strategies changed', stop_loss: 'emergency stop',
  manual_close: 'sold by hand', bot_stopped: 'bot stopped', delisted: 'no longer traded', end_of_backtest: 'end of the test',
}
/** Why a coin was sold, in words */
export const exitReason = (reason) => EXIT_REASONS[reason] || (reason || '').replaceAll('_', ' ')

const NEUTRAL = '#94a3b8'
export const profitColor = (value) => value === null || value === undefined ? NEUTRAL : isLoss(value) ? '#ef4444' : '#10b981'

// ─── PageHeader ───────────────────────────────────────────────
export function PageHeader({ title, subtitle, actions, onRefresh, loading }) {
  return (
    <div className="flex items-start justify-between gap-4 mb-6">
      <div>
        <h1 className="text-[18px] font-bold tracking-tight" style={{ color: 'var(--text-primary)' }}>{title}</h1>
        {subtitle && <p className="text-[13px] mt-0.5 text-muted">{subtitle}</p>}
      </div>
      <div className="flex items-center gap-2 flex-shrink-0">
        {actions}
        {onRefresh && (
          <button className="btn-ghost" onClick={onRefresh} disabled={loading} title="Refresh" aria-label="Refresh">
            <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
          </button>
        )}
      </div>
    </div>
  )
}

// ─── Notice: a message across the page ────────────────────────
const NOTICE = {
  red: { color: '#fca5a5', background: 'rgba(239,68,68,0.08)', border: '1px solid rgba(239,68,68,0.3)' },
  yellow: { color: '#fcd34d', background: 'rgba(245,158,11,0.06)', border: '1px solid rgba(245,158,11,0.2)' },
}
export function Notice({ tone = 'yellow', action, children }) {
  return (
    <div role={tone === 'red' ? 'alert' : 'status'} style={NOTICE[tone]}
      className="flex flex-col md:flex-row md:items-center justify-between gap-3 px-4 py-3 rounded-xl text-[12px]">
      <div className="flex items-start gap-3">
        <AlertTriangle size={14} className="flex-shrink-0 mt-0.5" />
        <div>{children}</div>
      </div>
      {action}
    </div>
  )
}

// ─── StatCard ─────────────────────────────────────────────────
export function StatCard({ title, value, subtitle, icon: Icon, accentColor = '#10b981', className = '' }) {
  return (
    <div className={`stat-card animate-fade-in ${className}`}>
      {/* accent glow at top matching color */}
      <div style={{
        position: 'absolute', top: 0, left: 0, right: 0, height: 1,
        background: `linear-gradient(90deg, transparent, ${accentColor}55, transparent)`
      }} />
      <div className="flex items-start justify-between gap-1 mb-3">
        <span className="text-[10px] font-semibold uppercase tracking-wide md:tracking-widest text-muted">{title}</span>
        {Icon && (
          <div className="p-1.5 rounded-lg" style={{ backgroundColor: `${accentColor}15`, border: `1px solid ${accentColor}25` }}>
            <Icon size={13} style={{ color: accentColor }} />
          </div>
        )}
      </div>
      <div className="stat-value font-bold mono tracking-tight mb-1" style={{ color: accentColor }}>{value}</div>
      {subtitle && <div className="text-[11px] text-muted">{subtitle}</div>}
    </div>
  )
}

/** A result in dollars: green with an arrow up, or red with an arrow down */
export function ResultCard({ value, ...props }) {
  return <StatCard {...props} value={fmtCurrency(value, { sign: true })} accentColor={profitColor(value)}
    icon={value && isLoss(value) ? TrendingDown : TrendingUp} />
}

// ─── Skeleton ─────────────────────────────────────────────────
export function Skeleton({ h = 16, w = '100%' }) {
  return <div className="skeleton" style={{ height: h, width: w }} />
}

export function SkeletonCard({ rows = 3 }) {
  return (
    <div className="card space-y-3">
      <Skeleton h={14} w="40%" />
      <Skeleton h={28} w="60%" />
      {Array.from({ length: rows - 2 }).map((_, i) => <Skeleton key={i} h={12} w={`${70 - i * 10}%`} />)}
    </div>
  )
}

// ─── EmptyState ───────────────────────────────────────────────
export function EmptyState({ icon: Icon, title, description }) {
  return (
    <div className="flex flex-col items-center justify-center py-14 px-6 text-center animate-fade-in">
      {Icon && (
        <div className="w-12 h-12 rounded-2xl flex items-center justify-center mb-4 text-muted"
          style={{ backgroundColor: 'rgba(255,255,255,0.04)', border: '1px solid var(--border)' }}>
          <Icon size={22} />
        </div>
      )}
      <p className="text-[14px] font-semibold mb-1" style={{ color: 'var(--text-secondary)' }}>{title}</p>
      {description && <p className="text-[12px] max-w-xs text-muted">{description}</p>}
    </div>
  )
}

// ─── InfoRow ──────────────────────────────────────────────────
export function InfoRow({ label, value, valueColor }) {
  return (
    <div className="flex items-center justify-between py-2" style={{ borderBottom: '1px solid var(--border)' }}>
      <span className="text-[12px] text-muted">{label}</span>
      <span className="text-[12px] font-semibold mono" style={{ color: valueColor || 'var(--text-primary)' }}>{value}</span>
    </div>
  )
}
