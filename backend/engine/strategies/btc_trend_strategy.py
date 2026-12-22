"""
BTC+ETH Trend — hold each coin (Bitcoin and Ethereum by default) only while it
is above its 50, 100 AND 200-day simple moving averages; otherwise hold cash
(USDT). Each coin gets an equal share of the allocation (47.5% each by default).

Why this strategy exists
------------------------
A portfolio-level comparison of documented strategies on 12 major coins
(daily candles 2019–2026, long-only, 0.15% cost per unit of turnover) found
the simplest one was the most robust: a Bitcoin trend filter. Academic work
on crypto momentum likewise finds time-series momentum (trend) well
supported, and cross-sectional coin rotation weak and fragile — which our
test confirmed (rotation: +5,000–13,000% in 2019–23, then −17% to +64% with
50–65% drawdowns on 2024–26).

Results of this exact rule (all three SMAs must agree, 25% emergency stop):
    2019–2026  +2,364%   max drawdown −43%
    2022–2026    +272%   max drawdown −27%   (BTC buy-and-hold: −5%, −67% DD)
    2024–2026     +85%   max drawdown −27%   (not used for any tuning)
Much of the long-run figure comes from the 2019–21 bull market; expect
losing or flat years (2022: 0%, 2025: 0%).

50/50 BTC+ETH (same rule per coin, 47.5% of the portfolio each):
    2019–2026  +2,210%   max drawdown −36%
    2022–2026    +187%   max drawdown −29%
    2024–2026     +85%   max drawdown −29%
Less return than BTC alone since 2022 (ETH was weaker), but fewer flat years
(2025: +21% vs 0%). Set BTC_TREND_SYMBOLS=BTC/USDT to trade Bitcoin alone.

Rules (closed daily candles only)
---------------------------------
In market : close > SMA50, close > SMA100 and close > SMA200.
Out       : any of the three is lost -> exit at the next check.
Stop      : emergency stop 25% below entry (never triggered 2019–2026;
            protects against flash crashes between daily closes).
Size      : `allocation` of portfolio value (default 95%) split equally
            between the symbols — a whole-portfolio allocation strategy,
            not a per-trade risk bet.
"""
import os
from typing import Optional

import pandas as pd

from .base_strategy import BaseStrategy, TradingSignal

DEFAULT_SYMBOLS = "BTC/USDT,ETH/USDT"
NO_TARGET_MULTIPLE = 10.0  # placeholder take-profit, never meant to be reached


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def _env_symbols() -> tuple[str, ...]:
    raw = os.getenv("BTC_TREND_SYMBOLS", "") or DEFAULT_SYMBOLS
    symbols = tuple(dict.fromkeys(s.strip().upper() for s in raw.split(",") if s.strip()))
    return symbols or tuple(DEFAULT_SYMBOLS.split(","))


def _display_name(symbols: tuple[str, ...]) -> str:
    return "+".join(s.split("/")[0] for s in symbols) + " Trend"


class BtcTrendStrategy(BaseStrategy):
    timeframe = "1d"
    timeframe_seconds = 24 * 60 * 60

    def __init__(
        self,
        sma_periods: tuple[int, ...] = (50, 100, 200),
        emergency_stop_percent: float = 25.0,
        allocation: Optional[float] = None,
        symbols: Optional[tuple[str, ...]] = None,
    ):
        self.symbols = tuple(symbols) if symbols else _env_symbols()   # only symbols this strategy trades
        super().__init__(_display_name(self.symbols))
        self.sma_periods = sma_periods
        self.emergency_stop_percent = emergency_stop_percent
        # Fraction of portfolio value held across all symbols while in the market
        self.allocation = allocation if allocation is not None else _env_float("BTC_TREND_ALLOCATION", 0.95)

    def allocation_per_symbol(self, tradable_symbols=None) -> float:
        """Each traded coin gets an equal share, so all of them in the market =
        `allocation`. Coins missing from the symbol list don't take a share."""
        traded = [s for s in self.symbols if tradable_symbols is None or s in tradable_symbols]
        return self.allocation / max(len(traded), 1)

    def requires_minimum_candles(self) -> int:
        return max(self.sma_periods) + 1

    def reset_state(self):
        """Stateless — part of the strategy interface the engine and backtester call."""

    def _in_market(self, ohlcv_dataframe: pd.DataFrame) -> bool:
        closes = ohlcv_dataframe["close"]
        last = closes.iloc[-1]
        return all(last > closes.rolling(p).mean().iloc[-1] for p in self.sma_periods)

    def compute_signal(self, symbol: str, ohlcv_dataframe: pd.DataFrame) -> Optional[TradingSignal]:
        """State-based: emits BUY whenever the coin is in an uptrend (the caller
        skips symbols that already have a position). Expects closed daily candles only."""
        if symbol not in self.symbols or len(ohlcv_dataframe) < self.requires_minimum_candles():
            return None
        if not self._in_market(ohlcv_dataframe):
            return None
        close = float(ohlcv_dataframe["close"].iloc[-1])
        return TradingSignal(
            symbol=symbol,
            strategy_name=self.name,
            signal_type="BUY",
            strength=0.8,
            price=close,
            suggested_stop_loss=round(close * (1 - self.emergency_stop_percent / 100), 8),
            suggested_take_profit=round(close * NO_TARGET_MULTIPLE, 8),
            details={
                **{f"sma{p}": round(float(ohlcv_dataframe["close"].rolling(p).mean().iloc[-1]), 2)
                   for p in self.sma_periods},
                "allocation": round(self.allocation, 4),
                "condition": "close_above_all_smas",
            },
        )

    def manage_position(self, ohlcv_dataframe: pd.DataFrame, entry_price: float,
                        opened_at, current_stop: float) -> tuple[float, bool]:
        """Returns (stop, exit_now): exit as soon as the uptrend condition breaks."""
        if len(ohlcv_dataframe) < self.requires_minimum_candles():
            return current_stop, False
        return current_stop, not self._in_market(ohlcv_dataframe)

    def weights_history(self, panel: dict[str, pd.DataFrame]) -> pd.DataFrame:
        """The same rule as daily target weights, used when this strategy is
        blended with the portfolio strategies."""
        close = panel["close"]
        traded = [s for s in self.symbols if s in close]
        up = pd.DataFrame(True, index=close.index, columns=traded)
        for period in self.sma_periods:
            up &= close[traded] > close[traded].rolling(period).mean()
        return (up * self.allocation_per_symbol(traded)).reindex(columns=close.columns, fill_value=0.0)

    def target_weights(self, frames: dict[str, pd.DataFrame]) -> dict[str, float]:
        from .portfolio_strategy import panel_from_frames
        return {s: float(w) for s, w in self.weights_history(panel_from_frames(frames)).iloc[-1].items()}
