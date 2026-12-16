import React, { useState, useEffect } from 'react'
import { ShieldAlert, TrendingUp } from 'lucide-react'
import { botApi } from '../api'
import { PageHeader, InfoRow } from '../components/ui'

export default function Analytics({ wsEvents }) {
  const [varData, setVarData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false)

  const fetchVarOnly = async () => {
    try {
      const varRes = await botApi.getVarReport()
      setVarData(varRes.data)
    } catch (e) {
      console.error(e)
    }
  }

  const fetchAll = async () => {
    try {
      const varRes = await botApi.getVarReport()
      setVarData(varRes.data)
    } catch (e) {
      console.error(e)
    } finally {
      setHasLoadedOnce(true)
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchAll()
    const interval = setInterval(fetchVarOnly, 1000)  // Only update VaR every second for speed
    return () => clearInterval(interval)
  }, [])

  // WebSocket real-time updates
  useEffect(() => {
    const latest = wsEvents?.[0]
    if (!latest) return
    if (latest.event === 'price_update') {
      fetchVarOnly()  // Fast VaR-only update on price changes
    } else if (latest.event === 'new_trade' || latest.event === 'trade_closed') {
      fetchAll()  // Full refresh on trades
    }
  }, [wsEvents])

  const handleRefresh = async () => {
    setLoading(true)
    await fetchAll()
  }

  if (loading && !hasLoadedOnce) {
    return (
      <div className="p-6 space-y-5">
        <div className="h-8 skeleton" style={{ width: 260 }} />
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <div className="card skeleton" style={{ height: 220 }} />
          <div className="card skeleton" style={{ height: 220 }} />
        </div>
      </div>
    )
  }

  return (
    <div className="p-6 space-y-5 animate-fade-in">
      <PageHeader
        title="Institutional Analytics"
        subtitle="Portfolio risk metrics for the trend-following strategies"
        onRefresh={handleRefresh}
        loading={loading}
      />

      {/* VaR / Risk Metrics */}
      <div className="card">
        <h2 className="text-sm font-semibold text-slate-300 mb-4 flex items-center gap-2">
          <ShieldAlert size={16} className="text-red-400" /> Portfolio Risk (VaR / CVaR)
          <span className="text-xs text-slate-500 font-normal ml-1">Basel III standard</span>
        </h2>
        {varData ? (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <div>
              <InfoRow label="VaR 95% (daily)" value={`$${Number(varData.var_95).toFixed(4)}`} valueColor="#f87171" />
              <InfoRow label="VaR 99% (daily)" value={`$${Number(varData.var_99).toFixed(4)}`} valueColor="#ef4444" />
              <InfoRow label="CVaR 95% (Expected Shortfall)" value={`$${Number(varData.cvar_95).toFixed(4)}`} valueColor="#fb923c" />
              <InfoRow label="CVaR 99%" value={`$${Number(varData.cvar_99).toFixed(4)}`} valueColor="#f97316" />
            </div>
            <div>
              <InfoRow label="Daily Volatility" value={`${Number(varData.daily_volatility).toFixed(4)}%`} />
              <InfoRow label="Annualized Volatility" value={`${Number(varData.annualized_volatility).toFixed(4)}%`} />
              <InfoRow label="Sharpe Ratio" value={varData.sharpe_ratio.toFixed(4)} valueColor={varData.sharpe_ratio > 1 ? '#34d399' : varData.sharpe_ratio > 0 ? '#94a3b8' : '#f87171'} />
              <InfoRow label="Sortino Ratio" value={varData.sortino_ratio.toFixed(4)} valueColor={varData.sortino_ratio > 1 ? '#34d399' : varData.sortino_ratio > 0 ? '#94a3b8' : '#f87171'} />
              <InfoRow label="Worst Single Trade" value={`-$${Number(varData.max_observed_loss).toFixed(4)}`} valueColor="#f87171" />
            </div>
          </div>
        ) : (
          <p className="text-[13px] text-center py-4" style={{ color: 'var(--text-muted)' }}>VaR data populates after first trades close</p>
        )}

        <div className="mt-4 p-3 rounded-lg text-xs text-slate-500 leading-relaxed" style={{ backgroundColor: '#1a2540' }}>
          <strong className="text-slate-400">Sortino vs Sharpe:</strong> Sharpe penalizes all volatility (good and bad). Sortino only penalizes downside deviation — preferred by asymmetric return strategies like this one. Hedge funds target Sortino {'>'} 2.0.
        </div>
      </div>

      {/* What we have vs. top funds */}
      <div className="card">
        <h2 className="text-sm font-semibold text-slate-300 mb-4 flex items-center gap-2">
          <TrendingUp size={16} className="text-blue-400" /> Institutional Feature Checklist
        </h2>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-2 text-xs">
          {[
            ['✅', 'BTC Trend: hold BTC above its 50/100/200-day averages', 'Tested on 2019–2026 Binance history'],
            ['✅', '4h Trend Following: EMA cross above EMA200', 'Positive in- and out-of-sample'],
            ['✅', 'ATR chandelier trailing stop', 'Lets winners run, cuts losers'],
            ['✅', 'Closed-candle signals only', 'No look-ahead from the forming candle'],
            ['✅', 'Market regime detection (ADX + volatility)', 'Context for the dashboard'],
            ['✅', 'Drawdown circuit breaker', 'Hard risk-off switch'],
            ['✅', 'VaR / CVaR (historical simulation)', 'Tail-risk estimate'],
            ['✅', 'Sharpe + Sortino ratio tracking', 'Risk-adjusted performance'],
            ['✅', 'Backtester with fees and slippage', 'Same strategy code as the live engine'],
            ['✅', 'TWAP execution algorithm', 'Minimize market impact on large fills'],
          ].map(([status, feature, note]) => (
            <div key={feature} className="flex items-start gap-2 py-1.5 border-b" style={{ borderColor: 'rgba(100,116,139,0.1)' }}>
              <span className="flex-shrink-0 w-5">{status}</span>
              <div>
                <span className={status === '✅' ? 'text-slate-300' : 'text-slate-500'}>{feature}</span>
                <span className="text-slate-600 ml-2">({note})</span>
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}
