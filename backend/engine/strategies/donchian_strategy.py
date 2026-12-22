"""
Donchian Ensemble: nine breakout trend models averaged into one signal.

Replicates "Catching Crypto Trends" (Zarattini, Pagani, Barbon, Swiss Finance
Institute Research Paper 25-80, 2025) for spot, long-only:
- Each model goes long when the close is the highest of the last n days and
  exits on the first close below a trailing stop. The stop is the channel
  midpoint and never moves down.
- n = 5, 10, 20, 30, 60, 90, 150, 250, 360. The score is the share of models
  that are long.
- Each coin is sized to a volatility target, in equal capital slots over the
  most traded coins, and re-traded only when off target by more than 20%.

The rules are the paper's; nothing here was tuned on our data. The one change
is `risk_scale`: the paper runs at about 9% portfolio volatility, which leaves
most of a spot account in cash, so the bot scales positions up (never above
98% invested).
"""
from typing import Optional

import numpy as np
import pandas as pd

from .portfolio_strategy import Panel, PortfolioStrategy, size_positions, universe_mask

LOOKBACKS = (5, 10, 20, 30, 60, 90, 150, 250, 360)


def _breakout_state(close: np.ndarray, high: np.ndarray, mid: np.ndarray) -> np.ndarray:
    state = np.zeros(len(close))
    in_market, stop = False, 0.0
    for t in range(len(close)):
        if np.isnan(high[t]):
            in_market = False
        elif in_market:
            if close[t] < stop:
                in_market = False
            else:
                stop = max(stop, mid[t])
        elif close[t] >= high[t]:
            in_market, stop = True, mid[t]
        state[t] = in_market
    return state


def donchian_score(close: pd.DataFrame, lookbacks: tuple[int, ...] = LOOKBACKS) -> pd.DataFrame:
    """Share of breakout models that are long, per coin and day (0 to 1)."""
    total = np.zeros(close.shape)
    values = close.to_numpy(dtype=float)
    for n in lookbacks:
        high = close.rolling(n, min_periods=n).max().to_numpy()
        low = close.rolling(n, min_periods=n).min().to_numpy()
        mid = 0.5 * (high + low)
        for j in range(values.shape[1]):
            total[:, j] += _breakout_state(values[:, j], high[:, j], mid[:, j])
    return pd.DataFrame(total / len(lookbacks), index=close.index, columns=close.columns)


class DonchianEnsembleStrategy(PortfolioStrategy):
    def __init__(self, risk_scale: Optional[float] = None, top_n: int = 20):
        super().__init__("Donchian Ensemble", risk_scale)
        self.top_n = top_n

    def weights_history(self, panel: Panel) -> pd.DataFrame:
        return size_positions(donchian_score(panel["close"]), panel,
                              universe_mask(panel, self.top_n), self.risk_scale)
