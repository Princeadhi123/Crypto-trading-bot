import React, { useState, useEffect } from 'react'
import { TrendingUp, BarChart2, Activity, ToggleLeft, ToggleRight, Cpu, Layers, Brain, Filter } from 'lucide-react'
import { BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer } from 'recharts'
import { botApi } from '../api'
import { PageHeader, EmptyState, SkeletonCard } from '../components/ui'

const strategyDescriptions = {
  btc_trend: {
    icon: TrendingUp,
    color: 'blue',
    description: 'BTC+ETH Trend — Splits 95% of the portfolio 50/50 between Bitcoin and Ethereum. Each coin is held only while its daily close is above its 50, 100 and 200-day averages, otherwise that half sits in USDT. 25% emergency stop. Backtest 2019–2026: +2,215%, max drawdown −36%; 2022–2026: +187%, −29%. Needs BTC/USDT and ETH/USDT in your symbol list; with only BTC/USDT it puts the full 95% into Bitcoin.',
    timeframe: '1d',
    type: 'Trend / Allocation',
  },
  donchian: {
    icon: Layers,
    color: 'emerald',
    description: 'Donchian Ensemble — Nine breakout rules (5 to 360 days) vote on each of the 20 most traded coins, and calmer coins get larger positions. Replicates a 2025 Swiss Finance Institute paper. Backtest 2024–2026 after costs: +51%, max drawdown −29%, against +79% for BTC+ETH Trend. Most of the gain came in 2024; 2025 lost 12%. Set max drawdown to 50% in Settings so a normal dip does not halt it.',
    timeframe: '1d',
    type: 'Trend / Portfolio',
  },
  llm_overseer: {
    icon: Brain,
    color: 'purple',
    description: 'LLM Overseer — The same breakout rules on the 10 most traded coins, resized once a week by the average vote of five open-weight LLMs (via Snowflake): Kimi K3.1 Pro, GLM-5.3, Gemma 4, Mistral Large 3 and Qwen3-Next. Backtest 2024–2026 after costs: +35%, max drawdown −23%. Without the LLMs the same rules made +37%. Over 10 years it is +2,794% with them and +3,588% without, so their advice has not paid off so far. Paper trading only.',
    timeframe: '1d, reviewed weekly',
    type: 'Decoder LLM / Experimental',
  },
  encoder: {
    icon: Filter,
    color: 'yellow',
    description: 'Encoder Filter — A small Transformer, retrained for each year on earlier data only, that resizes the breakout positions between 0 and 1.5 times. Backtest 2024–2026 after costs: +17%, max drawdown −29%, against +51% for the same rules without it. Over 10 years it is +2,492% against +3,307%. Kept for research; paper trading only.',
    timeframe: '1d',
    type: 'Transformer encoder / Experimental',
  },
}

function PortfolioPlan({ plan }) {
  const targets = Object.entries(plan?.targets || {})
  const invested = targets.reduce((sum, [, weight]) => sum + weight, 0)
  return (
    <div className="card space-y-3">
      <h2 className="text-[13px] font-semibold flex items-center gap-2" style={{ color: 'var(--text-primary)' }}>
        <Layers size={14} style={{ color: '#4ade80' }} /> Target portfolio
      </h2>
      {plan?.candle ? (
        <>
          <p className="text-xs text-slate-400">
            From the {plan.candle} close, {plan.coins_checked} coins checked: {(invested * 100).toFixed(0)}% invested,
            the rest in USDT.
          </p>
          {targets.map(([symbol, weight]) => (
            <div key={symbol} className="flex items-center gap-3 text-xs">
              <span className="text-slate-300 font-medium" style={{ width: 90 }}>{symbol}</span>
              <div className="flex-1 h-1.5 rounded-full overflow-hidden" style={{ backgroundColor: 'rgba(100,116,139,0.2)' }}>
                <div className="h-full rounded-full" style={{ width: `${Math.min(weight * 250, 100)}%`, backgroundColor: '#22c55e' }} />
              </div>
              <span className="font-mono text-slate-300" style={{ width: 52, textAlign: 'right' }}>{(weight * 100).toFixed(1)}%</span>
            </div>
          ))}
          {!targets.length && <p className="text-xs text-slate-400">No coin is in an uptrend, so everything stays in USDT.</p>}
        </>
      ) : (
        <p className="text-xs text-slate-400">
          Start the bot with Donchian Ensemble, LLM Overseer or Encoder Filter selected in Settings to see today&apos;s targets.
        </p>
      )}
      {plan?.llm?.view && (
        <p className="text-xs text-slate-400 pt-2" style={{ borderTop: '1px solid var(--border)' }}>
          <b className="text-slate-300">LLM view, {plan.llm.date}:</b> {plan.llm.view}
        </p>
      )}
    </div>
  )
}

const colorStyles = {
  blue: { bg: 'rgba(59,130,246,0.1)', border: 'rgba(59,130,246,0.25)', text: '#60a5fa' },
  emerald: { bg: 'rgba(34,197,94,0.1)', border: 'rgba(34,197,94,0.25)', text: '#4ade80' },
  purple: { bg: 'rgba(168,85,247,0.1)', border: 'rgba(168,85,247,0.25)', text: '#c084fc' },
  yellow: { bg: 'rgba(234,179,8,0.1)', border: 'rgba(234,179,8,0.25)', text: '#facc15' },
  teal: { bg: 'rgba(20,184,166,0.1)', border: 'rgba(20,184,166,0.25)', text: '#2dd4bf' },
}

export default function Strategies({ wsEvents }) {
  const [strategies, setStrategies] = useState([])
  const [performance, setPerformance] = useState([])
  const [livePerf, setLivePerf] = useState([])
  const [plan, setPlan] = useState(null)
  const [loading, setLoading] = useState(true)
  const [hasLoadedOnce, setHasLoadedOnce] = useState(false)

  const fetchData = async () => {
    try {
      const [strategiesRes, perfRes, livePerfRes, planRes] = await Promise.all([
        botApi.getStrategies(),
        botApi.getStrategyPerformance(),
        botApi.getLivePerformance(),
        botApi.getPortfolioPlan(),
      ])
      setStrategies(strategiesRes.data)
      setPerformance(perfRes.data)
      setLivePerf(livePerfRes.data)
      setPlan(planRes.data)
    } catch (e) {
      console.error(e)
    } finally {
      setHasLoadedOnce(true)
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchData()
    const interval = setInterval(fetchData, 1000)  // 1 second for real-time updates
    return () => clearInterval(interval)
  }, [])

  // WebSocket real-time updates
  useEffect(() => {
    const latest = wsEvents?.[0]
    if (!latest) return
    if (latest.event === 'new_trade' || latest.event === 'trade_closed') {
      fetchData()
    }
  }, [wsEvents])

  const toggleStrategy = async (id) => {
    try {
      await botApi.toggleStrategy(id)
      setStrategies(prev =>
        prev.map(s => s.id === id ? { ...s, enabled: !s.enabled } : s)
      )
    } catch (e) {
      console.error(e)
    }
  }

  const handleRefresh = async () => {
    setLoading(true)
    await fetchData()
  }

  if (loading && !hasLoadedOnce) {
    return (
      <div className="p-6 space-y-5">
        <div className="h-8 skeleton" style={{ width: 200 }} />
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          {[1,2,3,4].map(i => <SkeletonCard key={i} rows={4} />)}
        </div>
      </div>
    )
  }

  return (
    <div className="p-6 space-y-5 animate-fade-in">
      <PageHeader
        title="Strategies"
        subtitle="Configure and monitor your active trading algorithms"
        onRefresh={handleRefresh}
        loading={loading}
      />

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {strategies.map((strategy) => {
          const info = strategyDescriptions[strategy.id] || {}
          const Icon = info.icon || Activity
          const colorKey = info.color || 'blue'
          const cs = colorStyles[colorKey]
          return (
            <div key={strategy.id} className="card" style={{ position: 'relative' }}>
              <div className="flex items-start justify-between mb-3">
                <div className="flex items-center gap-3">
                  <div className="p-2 rounded-lg" style={{ backgroundColor: cs.bg, border: `1px solid ${cs.border}` }}>
                    <Icon size={18} style={{ color: cs.text }} />
                  </div>
                  <div>
                    <h3 className="font-semibold text-slate-200">{strategy.name}</h3>
                    <div className="flex items-center gap-2 mt-0.5">
                      <span className="text-xs px-1.5 py-0.5 rounded" style={{ backgroundColor: cs.bg, color: cs.text }}>
                        {info.type || 'Strategy'}
                      </span>
                      <span className="text-xs text-slate-500">{info.timeframe}</span>
                    </div>
                  </div>
                </div>
                <button
                  onClick={() => toggleStrategy(strategy.id)}
                  className="flex items-center gap-2 text-sm transition-colors"
                >
                  {strategy.enabled
                    ? <ToggleRight size={28} className="text-emerald-400" />
                    : <ToggleLeft size={28} className="text-slate-600" />
                  }
                </button>
              </div>
              <p className="text-xs text-slate-400 leading-relaxed mb-3">{info.description}</p>
              <div className={`flex items-center gap-1.5 text-xs font-medium ${strategy.enabled && strategy.selected ? 'text-emerald-400' : 'text-slate-500'}`}>
                <div className={`w-1.5 h-1.5 rounded-full ${strategy.enabled && strategy.selected ? 'bg-emerald-400 pulse-dot' : 'bg-slate-600'}`} />
                {!strategy.selected ? 'Off — select it in Settings to trade it' : strategy.enabled ? 'Active — scanning for signals' : 'Paused'}
              </div>
            </div>
          )
        })}
      </div>

      <PortfolioPlan plan={plan} />

      {performance.length > 0 && (
        <div className="card">
          <h2 className="text-[13px] font-semibold mb-4" style={{ color: 'var(--text-primary)' }}>Strategy Performance</h2>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <ResponsiveContainer width="100%" height={220}>
              <BarChart data={performance} layout="vertical">
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(100,116,139,0.15)" horizontal={false} />
                <XAxis type="number" tick={{ fontSize: 10, fill: '#64748b' }} tickFormatter={v => `$${v}`} />
                <YAxis type="category" dataKey="strategy" tick={{ fontSize: 10, fill: '#94a3b8' }} width={80} />
                <Tooltip
                  contentStyle={{ backgroundColor: '#141e35', border: '1px solid rgba(100,116,139,0.3)', borderRadius: 8 }}
                  labelStyle={{ color: '#cbd5e1' }}
                  formatter={(value) => [`$${value.toFixed(4)}`, 'Total P&L']}
                />
                <Bar dataKey="total_pnl" fill="#22c55e" radius={[0, 4, 4, 0]} />
              </BarChart>
            </ResponsiveContainer>

            <div className="space-y-3">
              {performance.map((perf) => (
                <div key={perf.strategy} className="rounded-xl p-3" style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border)' }}>
                  <div className="flex items-center justify-between mb-2">
                    <span className="text-sm font-semibold text-slate-200">{perf.strategy}</span>
                    <span className={`text-sm font-bold ${perf.total_pnl >= 0 ? 'text-emerald-400' : 'text-red-400'}`}>
                      {perf.total_pnl >= 0 ? '+' : ''}${perf.total_pnl.toFixed(4)}
                    </span>
                  </div>
                  <div className="flex gap-4 text-xs text-slate-400">
                    <span>Trades: <b className="text-slate-300">{perf.total_trades}</b></span>
                    <span>Win Rate: <b className={perf.win_rate >= 50 ? 'text-emerald-400' : 'text-red-400'}>{perf.win_rate}%</b></span>
                    <span>W/L: <b className="text-slate-300">{perf.wins}/{perf.losses}</b></span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {performance.length === 0 && (
        <div className="card">
          <EmptyState icon={BarChart2} title="No performance data yet" description="Start the bot and let it trade to see strategy analytics" />
        </div>
      )}

      <div className="card space-y-4">
        <h2 className="text-[13px] font-semibold flex items-center gap-2" style={{ color: 'var(--text-primary)' }}>
          <Cpu size={14} style={{ color: '#8b5cf6' }} /> Institutional Metrics (Live)
        </h2>
        {livePerf.length > 0 ? (
          <>
            <div className="overflow-x-auto">
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr>
                    <th style={{ textAlign: 'left', padding: '10px 16px', fontSize: '11px', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-muted)', borderBottom: '1px solid var(--border)', background: 'rgba(255,255,255,0.02)', width: '180px' }}>Strategy</th>
                    <th style={{ textAlign: 'right', padding: '10px 16px', fontSize: '11px', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-muted)', borderBottom: '1px solid var(--border)', background: 'rgba(255,255,255,0.02)', width: '140px' }}>Sharpe (rolling)</th>
                    <th style={{ textAlign: 'right', padding: '10px 16px', fontSize: '11px', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-muted)', borderBottom: '1px solid var(--border)', background: 'rgba(255,255,255,0.02)', width: '130px' }}>Kelly Fraction</th>
                    <th style={{ textAlign: 'right', padding: '10px 16px', fontSize: '11px', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-muted)', borderBottom: '1px solid var(--border)', background: 'rgba(255,255,255,0.02)', width: '200px' }}>Dynamic Weight</th>
                    <th style={{ textAlign: 'right', padding: '10px 16px', fontSize: '11px', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-muted)', borderBottom: '1px solid var(--border)', background: 'rgba(255,255,255,0.02)', width: '100px' }}>Win Rate</th>
                    <th style={{ textAlign: 'right', padding: '10px 16px', fontSize: '11px', fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--text-muted)', borderBottom: '1px solid var(--border)', background: 'rgba(255,255,255,0.02)', width: '80px' }}>Trades</th>
                  </tr>
                </thead>
                <tbody>
                  {livePerf.map((p) => (
                    <tr key={p.strategy} style={{ borderBottom: '1px solid rgba(255,255,255,0.04)' }}>
                      <td style={{ padding: '12px 16px', fontSize: '13px', width: '180px' }} className="font-medium text-slate-300">{p.strategy}</td>
                      <td style={{ padding: '12px 16px', fontSize: '13px', textAlign: 'right', width: '140px' }}>
                        <span className={`font-mono font-semibold ${p.rolling_sharpe > 0 ? 'text-emerald-400' : p.rolling_sharpe < 0 ? 'text-red-400' : 'text-slate-400'}`}>
                          {p.rolling_sharpe > 0 ? '+' : ''}{p.rolling_sharpe.toFixed(3)}
                        </span>
                      </td>
                      <td style={{ padding: '12px 16px', fontSize: '13px', textAlign: 'right', width: '130px' }}>
                        <span className="font-mono text-blue-300">{p.kelly_fraction.toFixed(4)}%</span>
                      </td>
                      <td style={{ padding: '12px 16px', fontSize: '13px', textAlign: 'right', width: '200px' }}>
                        <div className="flex items-center justify-end gap-2">
                          <div className="h-1.5 rounded-full w-16 overflow-hidden" style={{ backgroundColor: 'rgba(100,116,139,0.2)' }}>
                            <div className="h-full rounded-full" style={{ width: `${Math.min(p.dynamic_weight / 2 * 100, 100)}%`, backgroundColor: p.dynamic_weight >= 1.0 ? '#22c55e' : '#f59e0b' }} />
                          </div>
                          <span className={`font-mono text-xs ${p.dynamic_weight >= 1.0 ? 'text-emerald-400' : 'text-yellow-400'}`}>{p.dynamic_weight.toFixed(4)}x</span>
                        </div>
                      </td>
                      <td style={{ padding: '12px 16px', fontSize: '13px', textAlign: 'right', width: '100px' }}>
                        <span className={p.win_rate >= 50 ? 'text-emerald-400' : 'text-red-400'}>{p.win_rate}%</span>
                      </td>
                      <td style={{ padding: '12px 16px', fontSize: '13px', textAlign: 'right', width: '80px' }} className="text-slate-400">{p.total_trades}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="text-xs text-slate-500">Dynamic weights update after each closed trade. Kelly fraction = half-Kelly criterion based on rolling win rate and reward/risk ratio.</p>
          </>
        ) : (
          <p className="text-sm text-center py-8" style={{ color: 'var(--text-muted)' }}>
            No performance data yet. Start the bot and close some trades to populate institutional metrics.
          </p>
        )}
      </div>
    </div>
  )
}
