import React, { useState, useEffect, useCallback } from 'react'
import { flushSync } from 'react-dom'
import {
  Activity, DollarSign, Target, AlertTriangle,
  Play, Square, Zap, TrendingUp, TrendingDown, BarChart2, X
} from 'lucide-react'
import { RefreshCw } from 'lucide-react'
import { AreaChart, Area, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts'
import { botApi } from '../api'
import {
  StatCard, EmptyState,
  ChartTooltip, fmtCurrency, fmtPct, fmtPrice, fmtNumber, strategyLabel, hasPriceTarget
} from '../components/ui'

const DASHBOARD_PRICES_STORAGE_KEY = 'dashboard_market_prices'
const DASHBOARD_PRICE_TRENDS_STORAGE_KEY = 'dashboard_price_trends'

export default function Dashboard({ wsEvents }) {
  const [status, setStatus] = useState(null)
  const [portfolio, setPortfolio] = useState(null)
  const [positions, setPositions] = useState([])
  const [prices, setPrices] = useState(() => {
    try {
      const stored = sessionStorage.getItem(DASHBOARD_PRICES_STORAGE_KEY)
      return stored ? JSON.parse(stored) : {}
    } catch {
      return {}
    }
  })
  const [priceTrends, setPriceTrends] = useState(() => {
    try {
      const stored = sessionStorage.getItem(DASHBOARD_PRICE_TRENDS_STORAGE_KEY)
      return stored ? JSON.parse(stored) : {}
    } catch {
      return {}
    }
  })
  const [pnlChart, setPnlChart] = useState([])
  const [recentSignals, setRecentSignals] = useState([])
  const [loading, setLoading] = useState(false)
  const [botActionLoading, setBotActionLoading] = useState(false)
  const [closingPosition, setClosingPosition] = useState(null)
  const [resettingDrawdown, setResettingDrawdown] = useState(false)

  const applyPriceUpdate = useCallback((incomingPrices = {}) => {
    setPrices(prevPrices => {
      const prevEntries = prevPrices || {}
      setPriceTrends(prevTrends => {
        const nextTrends = { ...prevTrends }
        Object.entries(incomingPrices).forEach(([symbol, rawPrice]) => {
          const prevPrice = Number(prevEntries[symbol])
          const nextPrice = Number(rawPrice)
          if (!prevPrice && prevPrice !== 0) {
            if (!(symbol in nextTrends)) nextTrends[symbol] = 'flat'
            return
          }
          if (nextPrice > prevPrice) {
            nextTrends[symbol] = 'up'
          } else if (nextPrice < prevPrice) {
            nextTrends[symbol] = 'down'
          } else {
            nextTrends[symbol] = nextTrends[symbol] || 'flat'
          }
        })
        return nextTrends
      })
      return incomingPrices
    })
  }, [])

  useEffect(() => {
    try {
      sessionStorage.setItem(DASHBOARD_PRICES_STORAGE_KEY, JSON.stringify(prices))
    } catch {
    }
  }, [prices])

  useEffect(() => {
    try {
      sessionStorage.setItem(DASHBOARD_PRICE_TRENDS_STORAGE_KEY, JSON.stringify(priceTrends))
    } catch {
    }
  }, [priceTrends])

  const fetchAll = useCallback(async () => {
    try {
      const [statusRes, portfolioRes, positionsRes, pricesRes, signalsRes, chartRes] = await Promise.all([
        botApi.getStatus(),
        botApi.getPortfolio(),
        botApi.getPositions(),
        botApi.getMarketPrices(),
        botApi.getRecentSignals(),
        botApi.getPnlChart(7),
      ])
      setStatus(statusRes.data)
      setPortfolio(portfolioRes.data)
      setPositions(positionsRes.data)
      applyPriceUpdate(pricesRes.data)
      setRecentSignals(signalsRes.data)
      setPnlChart(chartRes.data)
    } catch (e) {
      console.error('Dashboard fetch error:', e)
    }
  }, [applyPriceUpdate])

  useEffect(() => {
    setLoading(true)
    fetchAll().finally(() => setLoading(false))
    const interval = setInterval(fetchAll, 1000)  // 1 second polling to match Portfolio page speed
    return () => clearInterval(interval)
  }, [fetchAll])

  useEffect(() => {
    const latest = wsEvents[0]
    if (!latest) return
    if (latest.event === 'price_update') {
      const newPrices = latest.data.prices || {}
      flushSync(() => {
        applyPriceUpdate(newPrices)
        
        if (latest.data.portfolio_value !== undefined) {
          setPortfolio(prev => {
            if (!prev) return prev
            if ((latest.data.active_positions_count ?? 0) === 0) {
              return {
                ...prev,
                available_balance: latest.data.available_balance,
                unrealized_pnl: 0,
              }
            }
            return {
              ...prev,
              total_equity: latest.data.portfolio_value,
              total_balance: latest.data.portfolio_value,
              available_balance: latest.data.available_balance,
              unrealized_pnl: latest.data.unrealized_pnl
            }
          })
        }
      })
      
      setPositions(prevPositions => 
        prevPositions.map(pos => {
          const newPrice = newPrices[pos.symbol]
          if (!newPrice) return pos
          
          const priceDiff = pos.side === 'BUY' 
            ? (newPrice - pos.entry_price) 
            : (pos.entry_price - newPrice)
          const unrealized_pnl = priceDiff * pos.quantity
          const unrealized_pnl_percent = (priceDiff / pos.entry_price) * 100
          
          return {
            ...pos,
            current_price: newPrice,
            unrealized_pnl,
            unrealized_pnl_percent
          }
        })
      )
    } else if (latest.event === 'new_trade' || latest.event === 'trade_closed') {
      fetchAll()
    }
  }, [wsEvents, fetchAll, applyPriceUpdate])

  const toggleBot = async () => {
    setBotActionLoading(true)
    try {
      if (status?.is_running) {
        await botApi.stopBot()
      } else {
        await botApi.startBot()
      }
      await fetchAll()
    } catch (e) {
      console.error('Bot toggle error:', e)
    } finally {
      setBotActionLoading(false)
    }
  }

  const handleResetDrawdown = async () => {
    if (!window.confirm(
      '⚠️ Reset Circuit Breaker?\n\n' +
      'This will acknowledge the realized loss and reset the high-water mark to your current balance. ' +
      'Trading will resume immediately.\n\n' +
      'Are you sure you want to continue?'
    )) {
      return
    }
    setResettingDrawdown(true)
    try {
      await botApi.resetDrawdown()
      await fetchAll()
    } catch (e) {
      console.error('Reset drawdown error:', e)
      alert(`Failed to reset circuit breaker: ${e.response?.data?.detail || e.message}`)
    } finally {
      setResettingDrawdown(false)
    }
  }

  const handleClosePosition = async (symbol) => {
    if (!window.confirm(`Close position ${symbol} at current market price?`)) {
      return
    }
    setClosingPosition(symbol)
    try {
      await botApi.closePosition(symbol)
      await fetchAll()
    } catch (e) {
      console.error('Close position error:', e)
      alert(`Failed to close position: ${e.message}`)
    } finally {
      setClosingPosition(null)
    }
  }

  const handleCloseAllPositions = async () => {
    if (!positions.length) return
    if (!confirm(`Close all ${positions.length} open position(s) at market price?`)) return
    
    setClosingPosition('all')
    try {
      await Promise.all(positions.map(pos => botApi.closePosition(pos.symbol)))
      await fetchAll()
    } catch (e) {
      console.error('Close all positions error:', e)
      alert(`Failed to close all positions: ${e.message}`)
    } finally {
      setClosingPosition(null)
    }
  }

  const handleRefresh = async () => {
    setLoading(true)
    await fetchAll()
    setLoading(false)
  }

  const isRunning = status?.is_running
  const pnl = portfolio?.realized_pnl || 0
  const pnlPositive = pnl >= 0
  const winRate = portfolio?.win_rate || 0
  const unrealizedPnl = portfolio?.unrealized_pnl || 0
  const unrealizedPositive = unrealizedPnl >= 0

  return (
    <div className="p-4 md:p-6 space-y-5 animate-fade-in">

      {/* ── Header ─────────────────────────────────────────────── */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-[18px] font-bold tracking-tight" style={{ color: 'var(--text-primary)' }}>
            Trading Dashboard
          </h1>
          <div className="flex items-center gap-2 mt-1">
            <span className={`badge ${status?.paper_trading ? 'badge-paper' : 'badge-live'}`}>
              {status?.paper_trading ? 'Paper Trading' : '⚡ Live Trading'}
            </span>
            {isRunning && (
              <div className="flex items-center gap-1.5">
                <div className="pulse-dot" />
                <span className="text-[11px] font-medium" style={{ color: '#34d399' }}>Active</span>
              </div>
            )}
          </div>
        </div>
        <div className="flex items-center gap-2">
          <button className="btn-ghost" onClick={handleRefresh} disabled={loading} title={loading ? 'Refreshing…' : 'Refresh'} aria-label="Refresh">
            <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
            <span className="hidden sm:inline">Refresh</span>
          </button>
          <button
            onClick={toggleBot}
            disabled={botActionLoading}
            className={isRunning ? 'btn-danger' : 'btn-primary'}
          >
            {isRunning ? <><Square size={12} />Stop Bot</> : <><Play size={12} />Start Bot</>}
          </button>
        </div>
      </div>

      {/* ── Circuit breaker warning ─────────────────────────────── */}
      {status?.circuit_breaker_active && (
        <div
          className="flex flex-col md:flex-row md:items-center justify-between gap-3 px-4 py-3 rounded-xl text-[12px]"
          style={{ background: 'rgba(239,68,68,0.08)', border: '1px solid rgba(239,68,68,0.3)' }}
        >
          <div className="flex items-center gap-3">
            <AlertTriangle size={16} style={{ color: '#ef4444', flexShrink: 0 }} />
            <div>
              <div style={{ color: '#fca5a5', fontWeight: 600, marginBottom: 2 }}>
                🚨 Circuit Breaker Triggered: Max Drawdown Exceeded
              </div>
              <div style={{ color: '#fecaca', fontSize: 11 }}>
                Trading is suspended to protect your capital. Review market conditions before resuming.
              </div>
            </div>
          </div>
          <button
            onClick={handleResetDrawdown}
            disabled={resettingDrawdown}
            className="px-4 py-2 rounded-lg text-[12px] font-semibold transition-all"
            style={{
              background: '#dc2626',
              color: 'white',
              opacity: resettingDrawdown ? 0.5 : 1,
              cursor: resettingDrawdown ? 'not-allowed' : 'pointer',
            }}
          >
            {resettingDrawdown ? 'Resetting...' : 'Acknowledge Loss & Resume Trading'}
          </button>
        </div>
      )}

      {/* ── Paper trading notice ────────────────────────────────── */}
      {status?.paper_trading && (
        <div
          className="flex items-center gap-3 px-4 py-3 rounded-xl text-[12px]"
          style={{ background: 'rgba(245,158,11,0.06)', border: '1px solid rgba(245,158,11,0.15)' }}
        >
          <AlertTriangle size={13} style={{ color: '#f59e0b', flexShrink: 0 }} />
          <span style={{ color: '#fcd34d' }}>
            <strong>Paper Trading Mode</strong> — Simulated balance only. No real funds at risk.
          </span>
        </div>
      )}

      {/* ── Stat row ────────────────────────────────────────────── */}
      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3 md:gap-4">
        <StatCard
          className="col-span-2 lg:col-span-1"
          title="Portfolio Value"
          value={fmtCurrency(portfolio?.total_equity, 4)}
          subtitle="Total equity"
          icon={DollarSign}
          accentColor="#10b981"
        />
        <StatCard
          title="Unrealized P&L"
          value={`${unrealizedPositive ? '+' : ''}${fmtCurrency(unrealizedPnl, 4)}`}
          subtitle={unrealizedPositive ? 'Open profit' : 'Open loss'}
          icon={unrealizedPositive ? TrendingUp : TrendingDown}
          accentColor={unrealizedPositive ? '#10b981' : '#ef4444'}
        />
        <StatCard
          title="Realized P&L"
          value={`${pnlPositive ? '+' : ''}${fmtCurrency(pnl, 4)}`}
          subtitle={`Win rate: ${winRate.toFixed(1)}%`}
          icon={pnlPositive ? TrendingUp : TrendingDown}
          accentColor={pnlPositive ? '#10b981' : '#ef4444'}
        />
        <StatCard
          title="Open Positions"
          value={positions.length}
          subtitle="Currently active"
          icon={Activity}
          accentColor="#3b82f6"
        />
        <StatCard
          title="Win Rate"
          value={`${winRate.toFixed(1)}%`}
          subtitle={`${portfolio?.winning_trades || 0}W / ${portfolio?.losing_trades || 0}L`}
          icon={Target}
          accentColor={winRate >= 50 ? '#10b981' : '#ef4444'}
        />
      </div>

      {/* ── Secondary stats row ─────────────────────────────────── */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 md:gap-4">
        <StatCard
          title="Total Trades"
          value={fmtNumber(portfolio?.total_trades)}
          icon={Activity}
          accentColor="#3b82f6"
        />
        <StatCard
          title="Daily P&L"
          value={`${(portfolio?.daily_pnl || 0) >= 0 ? '+' : ''}${fmtCurrency(portfolio?.daily_pnl)}`}
          icon={(portfolio?.daily_pnl || 0) >= 0 ? TrendingUp : TrendingDown}
          accentColor={(portfolio?.daily_pnl || 0) >= 0 ? '#10b981' : '#ef4444'}
        />
        <StatCard
          title="Profit Factor"
          value={portfolio?.profit_factor == null ? '—' : `${portfolio.profit_factor.toFixed(2)}×`}
          icon={Target}
          accentColor="#8b5cf6"
        />
        <StatCard
          title="Max Drawdown"
          value={fmtCurrency(portfolio?.max_drawdown, 4)}
          icon={AlertTriangle}
          accentColor="#f59e0b"
        />
      </div>

      {/* ── Chart + Prices ──────────────────────────────────────── */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        <div className="lg:col-span-2 card">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>
              Cumulative P&L
            </h2>
            <span className="text-[11px]" style={{ color: 'var(--text-muted)' }}>7 days</span>
          </div>
          {pnlChart.length > 0 ? (
            <ResponsiveContainer width="100%" height={210}>
              <AreaChart data={pnlChart} margin={{ top: 4, right: 4, left: 0, bottom: 0 }}>
                <defs>
                  <linearGradient id="pnlGrad" x1="0" y1="0" x2="0" y2="1">
                    <stop offset="0%" stopColor="#10b981" stopOpacity={0.25} />
                    <stop offset="100%" stopColor="#10b981" stopOpacity={0} />
                  </linearGradient>
                </defs>
                <CartesianGrid strokeDasharray="2 4" stroke="rgba(255,255,255,0.04)" />
                <XAxis
                  dataKey="date"
                  tick={{ fontSize: 10, fill: 'var(--text-muted)' }}
                  tickFormatter={v => v.split(' ')[0]}
                  axisLine={false}
                  tickLine={false}
                />
                <YAxis
                  tick={{ fontSize: 10, fill: 'var(--text-muted)' }}
                  tickFormatter={v => `$${v}`}
                  axisLine={false}
                  tickLine={false}
                  width={52}
                />
                <Tooltip content={<ChartTooltip formatter={v => fmtCurrency(v)} />} />
                <Area
                  type="monotone"
                  dataKey="cumulative_pnl"
                  stroke="#10b981"
                  fill="url(#pnlGrad)"
                  strokeWidth={2}
                  dot={false}
                  activeDot={{ r: 4, fill: '#10b981', strokeWidth: 0 }}
                />
              </AreaChart>
            </ResponsiveContainer>
          ) : (
            <EmptyState
              icon={BarChart2}
              title="No trade data yet"
              description="Start the bot to begin generating performance history"
            />
          )}
        </div>

        <div className="card">
          <h2 className="text-[13px] font-semibold mb-4" style={{ color: 'var(--text-primary)' }}>
            Market Prices
          </h2>
          <div className="space-y-0">
            {Object.entries(prices).slice(0, 6).map(([symbol, price]) => {
              const trend = priceTrends[symbol]
              const priceNum = Number(price)
              const priceColor = trend === 'up'
                ? '#10b981'
                : trend === 'down'
                  ? '#ef4444'
                  : 'var(--text-primary)'
              
              return (
                <div
                  key={symbol}
                  className="flex items-center justify-between py-2.5"
                  style={{ borderBottom: '1px solid var(--border)' }}
                >
                  <div className="flex items-center gap-2">
                    <div
                      className="w-6 h-6 rounded-lg flex items-center justify-center text-[9px] font-bold"
                      style={{ background: 'rgba(16,185,129,0.1)', color: '#10b981' }}
                    >
                      {symbol.slice(0, 2)}
                    </div>
                    <span className="text-[13px] font-medium" style={{ color: 'var(--text-secondary)' }}>
                      {symbol.replace('/USDT', '')}
                    </span>
                  </div>
                  <span className="text-[13px] font-semibold mono" style={{ color: priceColor }}>
                    {fmtPrice(priceNum)}
                  </span>
                </div>
              )
            })}
            {Object.keys(prices).length === 0 && (
              <p className="text-[12px] text-center py-6" style={{ color: 'var(--text-muted)' }}>
                Waiting for price data…
              </p>
            )}
          </div>
        </div>
      </div>

      {/* ── Positions + Signals ─────────────────────────────────── */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="card">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>
              Open Positions
            </h2>
            {positions.length > 0 && (
              <button
                onClick={handleCloseAllPositions}
                disabled={closingPosition === 'all'}
                className="px-3 py-1.5 rounded-lg text-xs font-medium transition-all"
                style={{
                  backgroundColor: 'rgba(239,68,68,0.1)',
                  color: '#f87171',
                  border: '1px solid rgba(239,68,68,0.2)',
                  opacity: closingPosition === 'all' ? 0.5 : 1
                }}
              >
                {closingPosition === 'all' ? 'Closing...' : 'Close All'}
              </button>
            )}
          </div>
          {positions.length === 0 ? (
            <EmptyState icon={Activity} title="No open positions" description="Signals will be executed automatically once the bot is running" />
          ) : (
            <div className="space-y-3">
              {positions.map((pos) => {
                const isProfit = pos.unrealized_pnl >= 0
                return (
                  <div
                    key={pos.trade_id}
                    className="rounded-xl p-3"
                    style={{
                      background: 'var(--bg-elevated)',
                      border: `1px solid ${isProfit ? 'rgba(16,185,129,0.15)' : 'rgba(239,68,68,0.15)'}`,
                    }}
                  >
                    <div className="flex items-center justify-between mb-2.5">
                      <div className="flex items-center gap-2">
                        <span className={`badge badge-${pos.side.toLowerCase()}`}>{pos.side}</span>
                        <span className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>
                          {pos.symbol}
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <div className="text-right">
                          <div className={`text-[14px] font-bold mono ${isProfit ? 'pnl-positive' : 'pnl-negative'}`}>
                            {isProfit ? '+' : ''}{fmtCurrency(pos.unrealized_pnl, 4)}
                          </div>
                          <div className={`text-[11px] ${isProfit ? 'pnl-positive' : 'pnl-negative'}`}>
                            {fmtPct(pos.unrealized_pnl_percent)}
                          </div>
                        </div>
                        <button
                          onClick={() => handleClosePosition(pos.symbol)}
                          disabled={closingPosition === pos.symbol}
                          className="p-1.5 rounded-lg transition-all hover:bg-red-500/10"
                          style={{ color: '#f87171', opacity: closingPosition === pos.symbol ? 0.5 : 1 }}
                          title="Close position at market price"
                        >
                          <X size={16} />
                        </button>
                      </div>
                    </div>
                    <div className="grid grid-cols-[1fr_1fr_minmax(0,auto)] md:grid-cols-3 gap-2 text-[11px]" style={{ color: 'var(--text-muted)' }}>
                      <div>Entry <div className="font-medium mono mt-0.5" style={{ color: 'var(--text-secondary)' }}>{fmtPrice(pos.entry_price)}</div></div>
                      <div>Current <div className="font-medium mono mt-0.5" style={{ color: 'var(--text-primary)' }}>{fmtPrice(pos.current_price)}</div></div>
                      <div title={pos.strategy}>Strategy <div className="font-medium mt-0.5 md:truncate" style={{ color: 'var(--text-secondary)', fontSize: 10 }}>{strategyLabel(pos.strategy)}</div></div>
                    </div>
                    <div className="flex flex-wrap gap-x-4 gap-y-1 mt-2.5 text-[10px]">
                      <span style={{ color: 'var(--text-muted)' }}>SL: <span style={{ color: '#f87171' }}>{fmtPrice(pos.stop_loss_price)}</span></span>
                      <span style={{ color: 'var(--text-muted)' }}>{hasPriceTarget(pos)
                        ? <>TP: <span style={{ color: '#34d399' }}>{fmtPrice(pos.take_profit_price)}</span></>
                        : 'Sells when the trend ends'}</span>
                      {pos.trailing_stop_activated && (
                        <span className="badge badge-hft" style={{ fontSize: 9 }}>Trail Active</span>
                      )}
                    </div>
                  </div>
                )
              })}
            </div>
          )}
        </div>

        <div className="card">
          <h2 className="text-[13px] font-semibold mb-4" style={{ color: 'var(--text-primary)' }}>
            Recent Signals
          </h2>
          {recentSignals.length === 0 ? (
            <EmptyState icon={Zap} title="No signals yet" description="Signals appear here as the bot scans markets" />
          ) : (
            <div>
              {recentSignals.slice(0, 8).map((signal, idx) => (
                <div
                  key={`${signal.symbol}-${idx}`}
                  className="flex items-center gap-3 py-2.5"
                  style={{ borderBottom: '1px solid var(--border)' }}
                >
                  <span className={`badge badge-${signal.signal_type.toLowerCase()} flex-shrink-0`}>
                    {signal.signal_type}
                  </span>
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center justify-between">
                      <span className="text-[13px] font-semibold" style={{ color: 'var(--text-primary)' }}>
                        {signal.symbol}
                      </span>
                    </div>
                    <div className="flex items-center justify-between mt-0.5">
                      <span className="text-[11px] mono" style={{ color: 'var(--text-muted)' }}>
                        {fmtPrice(Number(signal.price))}
                      </span>
                      <span className="text-[10px] truncate max-w-[140px]" title={signal.strategy} style={{ color: 'var(--text-muted)' }}>
                        {strategyLabel(signal.strategy)}
                      </span>
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

    </div>
  )
}
