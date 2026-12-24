"""
Day-by-day simulator for target-weight strategies.

Order of events for each day, the same as the live engine's: check emergency
stops against the day's low, then trade to the target at the close. Every fill
pays the fee and slippage. Targets for day t use candles up to day t, so they
only earn returns from day t+1.
"""
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from engine.strategies.portfolio_strategy import Panel

# The trading rules, shared with the running bot
FEE_RATE = 0.001                    # Binance takes 0.1% of every purchase and sale
SLIPPAGE_BPS = 5.0                  # a market order gets a price about 0.05% worse than the one shown
MIN_TRADE_USD = 5.0                 # exchanges refuse smaller orders
REBALANCE_THRESHOLD = 0.20          # a smaller difference from the target is left alone
EMERGENCY_STOP_PERCENT = 25.0       # a coin is sold at once this far below its average purchase price


def trade_mask(want: np.ndarray, have: np.ndarray, threshold: float = REBALANCE_THRESHOLD) -> np.ndarray:
    """Which coins to trade, given target and current USD values."""
    gap = np.abs(want - have)
    trade = (gap > threshold * np.maximum(want, 1e-9)) & (gap >= MIN_TRADE_USD)
    trade |= (want == 0) & (have > 0)                       # full exits always go through
    trade |= (have == 0) & (want >= MIN_TRADE_USD)          # and so do new entries
    return trade


@dataclass
class SimResult:
    equity: pd.Series
    trades: list[dict]
    turnover: float                 # traded value / equity, summed over the run
    exposure: pd.Series = field(default_factory=pd.Series)
    halted_on: Optional[pd.Timestamp] = None    # day the drawdown limit stopped all buying


def simulate(weights: pd.DataFrame, panel: Panel, start, end=None, *, initial: float = 10_000.0,
             fee_rate: float = FEE_RATE, slippage_bps: float = SLIPPAGE_BPS, threshold: float = REBALANCE_THRESHOLD,
             stop_pct: float = EMERGENCY_STOP_PERCENT, label: str = "",
             max_drawdown_pct: float = 100.0, max_volume_share: Optional[float] = None) -> SimResult:
    """max_drawdown_pct mirrors the live circuit breaker: past it, nothing new is bought.
    max_volume_share limits each trade to that part of the coin's volume of the day; the rest
    follows on later days. For early markets, which were too small to buy or sell at once."""
    dates = weights.loc[start:end].index
    symbols = list(weights.columns)
    target = weights.loc[dates].to_numpy()
    close = panel["close"][symbols].loc[dates].to_numpy()
    low = panel["low"][symbols].loc[dates].to_numpy()
    limit = np.full(close.shape, np.inf)
    if max_volume_share:
        limit = max_volume_share * panel["quote_volume"][symbols].loc[dates].fillna(0.0).to_numpy()
    slip = slippage_bps / 10_000
    n = len(symbols)
    qty, entry, opened = np.zeros(n), np.zeros(n), np.zeros(n, dtype=int)
    last_price = np.zeros(n)
    cash, turnover = initial, 0.0
    equity, exposure, trades = [], [], []

    def sell(j: int, amount: float, price: float, day: int, reason: str) -> None:
        nonlocal cash, turnover
        fill = price * (1 - slip)
        fee_out = amount * fill * fee_rate
        fee_in = amount * entry[j] * fee_rate       # already paid in cash; shown in the trade's PnL
        cash += amount * fill - fee_out
        turnover += amount * fill / max(value, 1e-9)
        pnl = amount * (fill - entry[j]) - fee_out - fee_in
        trades.append({
            "symbol": symbols[j], "side": "BUY", "strategy": label,
            "entry_price": float(entry[j]), "exit_price": float(fill), "quantity": float(amount),
            "pnl": float(pnl), "fees": float(fee_in + fee_out), "exit_reason": reason,
            "held_candles": int(day - opened[j]),
            "opened_at": str(dates[opened[j]]), "closed_at": str(dates[day]),
        })
        qty[j] -= amount
        if qty[j] * price < 1e-6:
            qty[j] = 0.0

    value = peak = initial
    halted, halted_on = False, None
    for day in range(len(dates)):
        price = close[day]
        held = np.flatnonzero(qty)
        for j in held:
            if np.isnan(price[j]):                  # delisted: out at the last traded price
                sell(j, qty[j], last_price[j], day, "delisted")
            elif stop_pct and low[day, j] <= entry[j] * (1 - stop_pct / 100):
                sell(j, qty[j], entry[j] * (1 - stop_pct / 100), day, "stop_loss")
        last_price = np.where(np.isnan(price), last_price, price)
        value = cash + float(qty @ last_price)

        peak = max(peak, value)
        if not halted and (peak - value) / peak * 100 >= max_drawdown_pct:
            halted, halted_on = True, dates[day]

        want = np.where(np.isnan(price), 0.0, np.nan_to_num(target[day])) * value
        have = qty * last_price
        gap = want - have
        trade = trade_mask(want, have, threshold)
        for j in np.flatnonzero(trade & (gap < 0)):
            closing = want[j] == 0
            amount = min(qty[j] if closing else -gap[j] / last_price[j], limit[day, j] / last_price[j])
            if amount <= 0:
                continue
            sell(j, amount, last_price[j], day,
                 "signal_exit" if closing else "rebalance")
        for j in np.flatnonzero(trade & (gap > 0) & (not halted)):
            fill = last_price[j] * (1 + slip)
            spend = min(gap[j], cash / (1 + fee_rate), limit[day, j])
            if spend < MIN_TRADE_USD:
                continue
            bought = spend / fill
            if qty[j] == 0:
                opened[j] = day
            entry[j] = (qty[j] * entry[j] + spend) / (qty[j] + bought)
            qty[j] += bought
            cash -= spend * (1 + fee_rate)
            turnover += spend / value
        value = cash + float(qty @ last_price)
        equity.append(value)
        exposure.append(1 - cash / value)

    for j in np.flatnonzero(qty):
        sell(j, qty[j], last_price[j], len(dates) - 1, "end_of_backtest")
    if equity:
        equity[-1] = cash
    return SimResult(pd.Series(equity, index=dates), trades, turnover, pd.Series(exposure, index=dates), halted_on)


def performance(equity: pd.Series) -> dict:
    returns = equity.pct_change().dropna()
    years = max(len(returns) / 365, 1e-9)
    std = returns.std()
    return {
        "return_pct": float((equity.iloc[-1] / equity.iloc[0] - 1) * 100),
        "cagr_pct": float(((equity.iloc[-1] / equity.iloc[0]) ** (1 / years) - 1) * 100),
        "vol_pct": float(std * np.sqrt(365) * 100),
        "sharpe": float(returns.mean() / std * np.sqrt(365)) if std > 0 else 0.0,
        "max_drawdown_pct": float((equity / equity.cummax() - 1).min() * 100),
    }
