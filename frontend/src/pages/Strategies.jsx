import React, { useState } from 'react'
import { TrendingUp, Activity, ToggleLeft, ToggleRight, Layers, Brain, Filter, Blend } from 'lucide-react'
import { botApi, errorText } from '../api'
import { useData } from '../hooks'
import { Notice, PageHeader, Skeleton, SkeletonCard, fmtCurrency, profitColor, strategyLabel } from '../components/ui'

const strategyDescriptions = {
  btc_trend: {
    icon: TrendingUp,
    color: 'blue',
    description: 'BTC+ETH Trend — Splits 95% of the portfolio 50/50 between Bitcoin and Ethereum. Each coin is held only while its daily close is above its 50, 100 and 200-day averages, otherwise that half sits in USDT. Backtest after costs: 5 years +183%, max drawdown −29%; 10 years ×507, −35%.',
    timeframe: 'Daily',
    type: 'Trend / Allocation',
  },
  trend_mix: {
    icon: Blend,
    color: 'teal',
    description: 'BTC+ETH Trend Mix — Two rules combined, with half of the money each. The first is BTC+ETH Trend: hold a coin only while it is above its 50, 100 and 200-day averages. The second is the 50-day rule: hold it while it is above its 50-day average. The second buys back sooner after a fall, but alone it dropped 40% over 5 years, which is why only half of the money follows it. Backtest after costs: 5 years +185%, max drawdown −30%, against +183% and −29% for BTC+ETH Trend; 10 years ×644 against ×507, with a larger drop (−42% against −35%). In 2022 it lost 22%, and BTC+ETH Trend 2%. New: it was chosen after seeing these same years, so its results may be flattering.',
    timeframe: 'Daily',
    type: 'Trend / Allocation',
  },
  donchian: {
    icon: Layers,
    color: 'emerald',
    description: 'Donchian Ensemble — Nine breakout rules (5 to 360 days) vote on each of the 20 most traded coins, and calmer coins get larger positions. Replicates a 2025 Swiss Finance Institute paper. Backtest 2024–2026 after costs: +51%, max drawdown −29%, against +79% for BTC+ETH Trend. Most of the gain came in 2024; 2025 lost 12%.',
    timeframe: 'Daily',
    type: 'Trend / Portfolio',
  },
  llm_overseer: {
    icon: Brain,
    color: 'purple',
    description: 'LLM Overseer — The same breakout rules on the 10 most traded coins, resized once a week by the average vote of five open-weight LLMs (via Snowflake): Kimi K3.1 Pro, GLM-5.3, Gemma 4, Mistral Large 3 and Qwen3-Next. Backtest 2024–2026 after costs: +36%, max drawdown −23%. Without the LLMs the same rules made +38%. Over 10 years it is +2,794% with them and +3,588% without, so their advice has not paid off so far. Paper trading only.',
    timeframe: 'Daily, reviewed weekly',
    type: 'Decoder LLM / Experimental',
  },
  encoder: {
    icon: Filter,
    color: 'yellow',
    description: 'Encoder Filter — The breakout rules pick the coins, then a small AI model (the encoder) decides how much to buy: from nothing up to 1.5 times the normal amount. We trained this model ourselves on past prices and trading volumes. To decide, it looks at the last 60 days of each coin. For every year it is trained again, using only the years before. Backtest 2024–2026 after costs: +18%, max drawdown −29%, against +51% for the same rules without it. Over 10 years it is +2,492% against +3,307%. Kept for research; paper trading only.',
    timeframe: 'Daily',
    type: 'Transformer encoder / Experimental',
  },
}

const LLM_NAMES = {
  'kimi-k3.1-pro': 'Kimi K3.1 Pro', 'glm-5.3': 'GLM-5.3', 'gemma-4-31b': 'Gemma 4', 'mistral-large3': 'Mistral Large 3',
  'qwen3-next-80b-a3b': 'Qwen3-Next',
}

function PortfolioPlan({ plan }) {
  const voters = Object.keys(plan?.llm?.votes || {}).map(m => LLM_NAMES[m] || m)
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
            <b className="text-slate-300">How much of your money the bot wants in each coin. This is not profit.</b>
            {targets.length > 0 && ` ${targets[0][0].split('/')[0]} at ${(targets[0][1] * 100).toFixed(1)}% means about ${fmtCurrency(targets[0][1] * 10000, { decimals: 0 })} of every $10,000.`}
            {` In total ${(invested * 100).toFixed(0)}% goes into coins and the rest stays in USDT.`}
            {` Based on the prices of ${plan.candle}, ${plan.coins_checked} coins checked.`}
          </p>
          <p className="text-xs text-slate-400">
            Each bar is the average of your active strategies. Trend rules pick the coins, not an AI. The LLMs and the
            encoder can only make their own strategy&apos;s positions larger or smaller.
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
          The target sizes appear here about a minute after the bot has started.
        </p>
      )}
      {plan?.llm?.view && (
        <p className="text-xs text-slate-400 pt-2" style={{ borderTop: '1px solid var(--border)' }}>
          <b className="text-slate-300">LLM view, {plan.llm.date}:</b> {plan.llm.view}
          {voters.length > 0 && <span className="block mt-1 text-muted">Written by {voters[0]}. Votes on the sizes: {voters.join(', ')}.</span>}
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

export default function Strategies({ overview }) {
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const { data, error, loading, refresh } = useData(async () => {
    const [strategies, plan] = await Promise.all([botApi.getStrategies(), botApi.getPlan()])
    return { strategies, plan }
  }, [], 5_000)
  const { data: results } = useData(botApi.getStrategyResults, [overview?.trades_version])
  const running = overview?.is_running

  const toggle = async (strategy) => {
    const others = data.strategies.some(s => s.selected && s.enabled && s.id !== strategy.id)
    const effect = !strategy.enabled ? 'Within a minute, the bot buys and sells coins until this strategy has its share of the money.'
      : others ? 'Within a minute, the bot sells what only this strategy wanted, and the others get its share of the money.'
      : 'No other strategy is active, so the bot sells all its coins within a minute.'
    if (running && !window.confirm(`${strategy.enabled ? 'Pause' : 'Resume'} ${strategy.name}?\n\n${effect}`)) return
    setBusy(true)
    setMessage('')
    try {
      await botApi.toggleStrategy(strategy.id)
    } catch (problem) {
      setMessage(errorText(problem))
    }
    refresh()
    setBusy(false)
  }

  return (
    <div className="p-4 md:p-6 space-y-5 animate-fade-in">
      <PageHeader title="Strategies" subtitle="What each strategy does, and what they want to hold now" onRefresh={refresh} loading={loading} />
      {(message || error) && <Notice tone="red">{message || errorText(error, 'The strategies could not be loaded. Trying again…')}</Notice>}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        {!data && [1, 2, 3, 4].map(i => <SkeletonCard key={i} rows={4} />)}
        {data?.strategies.map((strategy) => {
          const info = strategyDescriptions[strategy.id] || {}
          const Icon = info.icon || Activity
          const cs = colorStyles[info.color || 'blue']
          const trading = strategy.selected && strategy.enabled
          return (
            <div key={strategy.id} className="card">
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
                      <span className="text-xs text-muted">{info.timeframe}</span>
                    </div>
                  </div>
                </div>
                {strategy.selected && (
                  <button onClick={() => toggle(strategy)} disabled={busy || loading || !overview} role="switch" aria-checked={strategy.enabled}
                    aria-label={strategy.name} title={strategy.enabled ? 'Pause' : 'Resume'} className="disabled:opacity-50">
                    {strategy.enabled ? <ToggleRight size={28} className="text-emerald-400" /> : <ToggleLeft size={28} className="text-muted" />}
                  </button>
                )}
              </div>
              <p className="text-xs text-slate-400 leading-relaxed mb-3">{info.description}</p>
              <div className={`flex items-center gap-1.5 text-xs font-medium ${trading && running ? 'text-emerald-400' : 'text-muted'}`}>
                <div className={`w-1.5 h-1.5 rounded-full ${trading && running ? 'bg-emerald-400 pulse-dot' : 'bg-slate-600'}`} />
                {!strategy.selected ? 'Not used. Select it on the Settings page to trade it.'
                  : !strategy.enabled ? 'Paused' : running ? 'Active' : 'Selected. It trades while the bot is running.'}
              </div>
            </div>
          )
        })}
      </div>

      {data && <PortfolioPlan plan={data.plan} />}

      <div className="card">
        <h2 className="text-[13px] font-semibold mb-1" style={{ color: 'var(--text-primary)' }}>Results so far</h2>
        <p className="text-xs text-muted mb-4">
          Closed trades only. Strategies that trade together share one result, because they decide on every coin together.
        </p>
        {!results ? <Skeleton h={60} /> : !results.length ? <p className="text-xs text-slate-400">No closed trades yet.</p> : (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
            {results.map(r => (
              <div key={r.strategy} className="rounded-xl p-3" style={{ background: 'var(--bg-elevated)', border: '1px solid var(--border)' }}>
                <div className="flex items-start justify-between gap-3 mb-2">
                  <div>
                    <div className="text-sm font-semibold text-slate-200">{strategyLabel(r.strategy)}</div>
                    {strategyLabel(r.strategy) !== r.strategy && <div className="text-xs text-muted mt-0.5">{r.strategy}</div>}
                  </div>
                  <span className="text-sm font-bold mono" style={{ color: profitColor(r.total_pnl) }}>{fmtCurrency(r.total_pnl, { sign: true })}</span>
                </div>
                <div className="flex gap-4 text-xs text-muted">
                  <span>Trades: <b className="text-slate-300">{r.total_trades}</b></span>
                  <span>Won: <b className="text-slate-300">{r.wins}</b></span>
                  <span>Lost: <b className="text-slate-300">{r.losses}</b></span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
