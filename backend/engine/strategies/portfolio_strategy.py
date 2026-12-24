"""
Base class of all strategies. Each one decides a target weight for every coin at once.

A strategy turns a panel of closed daily candles into one row of target weights per
day. Weights are long-only, sum to at most MAX_GROSS (no leverage), and row t may
only use candles up to and including day t. The live engine, the Backtesting Lab and
the research scripts all call the same code.
"""
import os
from abc import ABC, abstractmethod
from typing import Optional

import numpy as np
import pandas as pd

from engine.candles import LIVE_SYMBOLS

DAYS_PER_YEAR = 365
MAX_GROSS = 0.98            # the rest stays in USDT to pay fees
MAX_COIN_WEIGHT = 0.40
BASE_VOL_TARGET = 0.25      # annualised volatility target per coin (Zarattini et al., 2025)
VOL_WINDOW = 90
MIN_HISTORY_DAYS = 365      # a coin must have traded this long before it is eligible
MIN_MEDIAN_VOLUME = 2e6     # median daily USD volume over 30 days

Panel = dict[str, pd.DataFrame]


def panel_from_frames(frames: dict[str, pd.DataFrame]) -> Panel:
    """Per-symbol OHLCV frames -> {field: DataFrame[date x symbol]}, aligned by date."""
    indexed = {s: f.set_index("timestamp") for s, f in frames.items() if f is not None and len(f)}
    panel = {field: pd.DataFrame({s: f[field] for s, f in indexed.items()}).sort_index()
             for field in ("open", "high", "low", "close")}
    panel["quote_volume"] = pd.DataFrame(
        {s: f["close"] * f["volume"] for s, f in indexed.items()}).sort_index()
    return panel


def realized_vol(close: pd.DataFrame, window: int = VOL_WINDOW) -> pd.DataFrame:
    returns = close.pct_change(fill_method=None)
    return returns.rolling(window, min_periods=window // 2).std() * np.sqrt(DAYS_PER_YEAR)


def universe_mask(panel: Panel, top_n: int) -> pd.DataFrame:
    """Point-in-time universe, re-picked at each month end: the most traded coins
    that had at least a year of history at that moment."""
    close, volume = panel["close"], panel["quote_volume"]
    median_volume = volume.rolling(30, min_periods=20).median()
    eligible = (close.notna().cumsum() >= MIN_HISTORY_DAYS) & (median_volume >= MIN_MEDIAN_VOLUME) & close.notna()
    rank = median_volume.where(eligible).rank(axis=1, ascending=False)
    picked = (rank <= top_n)
    picked = picked[picked.index.is_month_end].astype(float).reindex(close.index).ffill().fillna(0.0) > 0
    return picked & close.notna()


def size_positions(score: pd.DataFrame, panel: Panel, mask: pd.DataFrame, risk_scale: float) -> pd.DataFrame:
    """score in [0, 1] -> weights: equal capital slots, each scaled to a volatility
    target, capped per coin and in total."""
    slots = mask.sum(axis=1).clip(lower=1)
    vol = realized_vol(panel["close"]).clip(lower=0.10)
    raw = (score.clip(0, 1) * mask).mul(1 / slots, axis=0) * (risk_scale * BASE_VOL_TARGET / vol)
    raw = raw.fillna(0.0).clip(upper=MAX_COIN_WEIGHT)
    gross = raw.sum(axis=1)
    return raw.mul((MAX_GROSS / gross.where(gross > MAX_GROSS)).fillna(1.0), axis=0)


class PortfolioStrategy(ABC):
    symbols: tuple[str, ...] = LIVE_SYMBOLS     # the coins it may hold
    top_n: Optional[int] = 20                   # it picks that many of them, by trading volume. None: always the same coins

    def __init__(self, name: str, risk_scale: Optional[float] = None):
        self.name = name
        self.enabled = True                     # False while it is paused on the Strategies page
        if risk_scale is None:
            try:
                risk_scale = float(os.getenv("PORTFOLIO_RISK_SCALE", "3.0"))
            except ValueError:
                risk_scale = 3.0
        self.risk_scale = risk_scale

    def unseen_since(self) -> Optional[pd.Timestamp]:
        """Backtest days before this one may flatter the strategy, because its trained model
        could already know them. None: plain rules, nothing to know."""
        return None

    @abstractmethod
    def weights_history(self, panel: Panel) -> pd.DataFrame:
        """Target weights for every day of the panel (date x symbol), causal."""

    def prepare_live(self, panel: Panel) -> None:
        """Hook run (in a worker thread) before live weights are read, e.g. to call an API."""

    def target_weights(self, frames: dict[str, pd.DataFrame]) -> dict[str, float]:
        """Weights to hold now, from closed candles only."""
        panel = panel_from_frames(frames)
        self.prepare_live(panel)
        return {s: float(w) for s, w in self.weights_history(panel).iloc[-1].items()}
