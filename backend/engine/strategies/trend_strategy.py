"""
Trend Following — long-only EMA trend strategy on 4h candles.

Why this strategy exists
------------------------
Replaying the bot's 888 closed paper trades (1m HFT mode) on real Binance
candles showed the entries had no edge large enough to survive 0.2%
round-trip fees: 97.5% of 600 alternative SL/TP/trailing configurations
still lost money on the same entries. Testing on 2022–2026 Binance history
found that every strategy family lost money out-of-sample on 15m and 1h,
while a slow EMA trend filter on 4h candles was positive both in-sample
(2022–24) and out-of-sample (2025–26).

Rules (all evaluated on CLOSED candles only — no repainting)
-----------------------------------------------------------
Entry  : EMA(fast) crosses above EMA(slow) AND close > EMA(regime).
Stop   : Chandelier trail — highest close since entry minus k × ATR,
         recomputed every closed candle. Never moves down.
Exit   : EMA(fast) closes back below EMA(slow), or the trailing stop is hit.
Target : None. The engine needs a take-profit price, so an unreachable
         placeholder (10× entry) is used. Capping winners destroys trend
         following: a few +100–350% trades produce most of its profit.
"""
from typing import Optional

import numpy as np
import pandas as pd

from .base_strategy import BaseStrategy, TradingSignal

TREND_STRATEGY_NAME = "Trend Following"
# Placeholder take-profit multiple of entry — never meant to be reached
NO_TARGET_MULTIPLE = 10.0


class TrendFollowingStrategy(BaseStrategy):
    timeframe = "4h"
    timeframe_seconds = 4 * 60 * 60

    def __init__(
        self,
        fast_ema_period: int = 20,
        slow_ema_period: int = 50,
        regime_ema_period: int = 200,
        atr_period: int = 14,
        atr_stop_multiplier: float = 4.0,
        signal_strength: float = 0.8,
    ):
        super().__init__(TREND_STRATEGY_NAME)
        self.fast_ema_period = fast_ema_period
        self.slow_ema_period = slow_ema_period
        self.regime_ema_period = regime_ema_period
        self.atr_period = atr_period
        self.atr_stop_multiplier = atr_stop_multiplier
        self.signal_strength = signal_strength
        # Emit each crossover once: the cross stays "true" on the last closed
        # candle for the whole next 4h, and re-entering after a stop-out inside
        # that window is not what the strategy was validated on.
        self._last_signal_bar: dict[str, object] = {}

    def requires_minimum_candles(self) -> int:
        return self.regime_ema_period + 50

    def reset_state(self):
        """Forget emitted signals (used before each independent backtest run)."""
        self._last_signal_bar = {}

    # ── Indicators ──────────────────────────────────────────────────────
    def _atr(self, df: pd.DataFrame) -> pd.Series:
        prev_close = df["close"].shift(1)
        true_range = pd.concat([
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ], axis=1).max(axis=1)
        return true_range.ewm(alpha=1 / self.atr_period, adjust=False).mean()

    def _indicators(self, df: pd.DataFrame) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
        closes = df["close"]
        fast = closes.ewm(span=self.fast_ema_period, adjust=False).mean()
        slow = closes.ewm(span=self.slow_ema_period, adjust=False).mean()
        regime = closes.ewm(span=self.regime_ema_period, adjust=False).mean()
        return fast, slow, regime, self._atr(df)

    # ── Entry ───────────────────────────────────────────────────────────
    def compute_signal(self, symbol: str, ohlcv_dataframe: pd.DataFrame) -> Optional[TradingSignal]:
        """Expects closed candles only (see drop_unclosed_candle)."""
        if len(ohlcv_dataframe) < self.requires_minimum_candles():
            return None
        fast, slow, regime, atr = self._indicators(ohlcv_dataframe)
        close = float(ohlcv_dataframe["close"].iloc[-1])
        current_atr = float(atr.iloc[-1])
        crossed_up = fast.iloc[-1] > slow.iloc[-1] and fast.iloc[-2] <= slow.iloc[-2]
        if not crossed_up or close <= regime.iloc[-1] or not np.isfinite(current_atr) or current_atr <= 0:
            return None
        bar_id = ohlcv_dataframe["timestamp"].iloc[-1]
        if self._last_signal_bar.get(symbol) == bar_id:
            return None
        self._last_signal_bar[symbol] = bar_id
        return TradingSignal(
            symbol=symbol,
            strategy_name=self.name,
            signal_type="BUY",
            strength=self.signal_strength,
            price=close,
            suggested_stop_loss=round(close - self.atr_stop_multiplier * current_atr, 8),
            suggested_take_profit=round(close * NO_TARGET_MULTIPLE, 8),
            details={
                "ema_fast": round(float(fast.iloc[-1]), 8),
                "ema_slow": round(float(slow.iloc[-1]), 8),
                "ema_regime": round(float(regime.iloc[-1]), 8),
                "atr": round(current_atr, 8),
                "condition": "ema_cross_up_above_regime",
            },
        )

    # ── Position management ─────────────────────────────────────────────
    def manage_position(self, ohlcv_dataframe: pd.DataFrame, entry_price: float,
                        opened_at, current_stop: float) -> tuple[float, bool]:
        """Returns (new_stop, exit_now) for an open long, using closed candles.
        new_stop never decreases; exit_now is True once the fast EMA is back
        below the slow EMA on a candle that closed after the entry."""
        if len(ohlcv_dataframe) < self.slow_ema_period + 2:
            return current_stop, False
        fast, slow, _, atr = self._indicators(ohlcv_dataframe)
        timestamps = pd.to_datetime(ohlcv_dataframe["timestamp"])
        opened = pd.Timestamp(opened_at)
        if timestamps.dt.tz is None and opened.tzinfo is not None:
            opened = opened.tz_convert("UTC").tz_localize(None)
        elif timestamps.dt.tz is not None and opened.tzinfo is None:
            opened = opened.tz_localize("UTC")
        # Candles whose close happened after the entry
        closes_after = timestamps + pd.Timedelta(seconds=self.timeframe_seconds) > opened
        since_entry = ohlcv_dataframe.loc[closes_after.values, "close"]
        new_stop = current_stop
        current_atr = float(atr.iloc[-1])
        if not since_entry.empty and np.isfinite(current_atr):
            highest_close = max(float(since_entry.max()), entry_price)
            new_stop = max(current_stop, highest_close - self.atr_stop_multiplier * current_atr)
        exit_now = bool(closes_after.iloc[-1]) and fast.iloc[-1] < slow.iloc[-1]
        return round(new_stop, 8), exit_now
