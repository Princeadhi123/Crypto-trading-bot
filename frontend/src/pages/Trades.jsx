import React, { useState } from 'react'
import { History, ChevronLeft, ChevronRight, Search, Filter } from 'lucide-react'
import { botApi, errorText } from '../api'
import { useData } from '../hooks'
import { EmptyState, Notice, PageHeader, Skeleton, exitReason, fmtCurrency, fmtPct, fmtPrice, fmtQty, isLoss, strategyLabel } from '../components/ui'

const PAGE_SIZE = 20
const time = (iso) => iso ? new Date(iso).toLocaleString() : '—'

function TradeRow({ trade }) {
  const { profit_loss: result, profit_loss_percent: percent } = trade
  const color = result != null && isLoss(result) ? 'pnl-negative' : 'pnl-positive'
  return (
    <tr>
      <td className="order-first col-span-4">
        <div className="font-semibold" style={{ color: 'var(--text-primary)', fontSize: 13 }}>{trade.symbol}</div>
        <div className="text-[10px] mt-0.5 truncate max-w-[160px] text-muted" title={trade.strategy}>{strategyLabel(trade.strategy)}</div>
      </td>
      <td className="order-first max-md:text-right">
        {result == null ? <span className="text-muted">—</span> : (
          <div>
            <span className={`mono ${color}`} style={{ fontSize: 12 }}>{fmtCurrency(result, { sign: true })}</span>
            <div className={`text-[10px] ${color}`}>{fmtPct(percent)}</div>
          </div>
        )}
      </td>
      <td data-label="Entry" className="mono" style={{ color: 'var(--text-secondary)', fontSize: 12 }}>{fmtPrice(trade.entry_price)}</td>
      <td data-label="Exit" className="mono" style={{ color: 'var(--text-secondary)', fontSize: 12 }}>{fmtPrice(trade.exit_price)}</td>
      <td data-label="Amount" className="mono text-muted" style={{ fontSize: 12 }}>{fmtQty(trade.quantity)}</td>
      <td data-label="Bought" className="text-[11px] text-muted">{time(trade.opened_at)}</td>
      <td data-label="Sold" className="text-[11px] text-muted">{time(trade.closed_at)}</td>
      <td className="max-md:self-center">
        <span className={`badge badge-${trade.status}`}>{trade.status}</span>
        {trade.exit_reason && <div className="text-[10px] mt-1 text-muted">{exitReason(trade.exit_reason)}</div>}
      </td>
    </tr>
  )
}

export default function Trades({ version }) {
  const [page, setPage] = useState(0)
  const [status, setStatus] = useState('')
  const [symbol, setSymbol] = useState('')
  const { data, error, loading, refresh } = useData(async () => {
    const filter = { status: status || undefined, symbol: symbol.trim() || undefined }
    const [trades, { count }] = await Promise.all([
      botApi.getTrades({ ...filter, limit: PAGE_SIZE, offset: page * PAGE_SIZE }), botApi.getTradeCount(filter)])
    return { trades, count }
  }, [page, status, symbol, version])

  const filterBy = (set) => (event) => { set(event.target.value); setPage(0) }
  const count = data?.count ?? 0
  const pages = Math.ceil(count / PAGE_SIZE)
  const firstButton = Math.max(0, Math.min(page - 2, pages - 5))

  return (
    <div className="p-4 md:p-6 space-y-5 animate-fade-in">
      <PageHeader title="Trade History" subtitle={data ? `${count.toLocaleString()} ${count === 1 ? 'trade' : 'trades'}, the latest purchase or sale first` : 'Loading…'}
        onRefresh={refresh} loading={loading} />
      {error && <Notice tone="red">{errorText(error, 'The trades could not be loaded. Trying again…')}</Notice>}

      <div className="flex gap-3 flex-wrap">
        <div className="relative flex-1 min-w-[200px] md:max-w-[280px]">
          <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
          <input type="text" placeholder="Coin, for example BTC" aria-label="Coin" maxLength={20} value={symbol} onChange={filterBy(setSymbol)}
            className="input-field" style={{ paddingLeft: 36 }} />
        </div>
        <div className="relative">
          <Filter size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
          <select aria-label="Status" value={status} onChange={filterBy(setStatus)}
            className="input-field appearance-none cursor-pointer" style={{ paddingLeft: 36, paddingRight: 32, width: 'auto' }}>
            <option value="">Open and closed</option>
            <option value="open">Open</option>
            <option value="closed">Closed</option>
          </select>
        </div>
      </div>

      <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
        {!data ? <div className="p-4"><Skeleton h={160} /></div> : data.trades.length === 0 ? (
          <EmptyState icon={History} title="No trades found"
            description={symbol || status ? 'No trade matches your search' : 'Trades appear here once the bot has bought something'} />
        ) : (
          <div className="overflow-x-auto">
            <table className="data-table stacked">
              <thead>
                <tr>{['Coin', 'P&L', 'Entry', 'Exit', 'Amount', 'Bought', 'Sold', 'Status'].map(h => <th key={h}>{h}</th>)}</tr>
              </thead>
              <tbody>{data.trades.map(trade => <TradeRow key={trade.id} trade={trade} />)}</tbody>
            </table>
          </div>
        )}
      </div>

      {pages > 1 && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="text-[12px] text-muted">Page {page + 1} of {pages}</span>
          <div className="flex items-center gap-1.5">
            <button className="btn-ghost" style={{ padding: '5px 8px' }} onClick={() => setPage(page - 1)} disabled={page === 0} aria-label="Previous page">
              <ChevronLeft size={13} />
            </button>
            {Array.from({ length: Math.min(5, pages) }, (_, i) => firstButton + i).map(number => (
              <button key={number} onClick={() => setPage(number)} aria-label={`Page ${number + 1}`} aria-current={number === page ? 'page' : undefined}
                style={{
                  width: 28, height: 28, borderRadius: 6, fontSize: 12, fontWeight: 500,
                  background: number === page ? '#10b981' : 'transparent',
                  color: number === page ? 'white' : 'var(--text-muted)',
                  border: number === page ? 'none' : '1px solid var(--border)',
                }}>
                {number + 1}
              </button>
            ))}
            <button className="btn-ghost" style={{ padding: '5px 8px' }} onClick={() => setPage(page + 1)} disabled={page >= pages - 1} aria-label="Next page">
              <ChevronRight size={13} />
            </button>
          </div>
        </div>
      )}
    </div>
  )
}
