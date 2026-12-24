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

Bitcoin alone earned more since 2022, because Ethereum was weaker, but had more
flat years. Set BTC_TREND_SYMBOLS=BTC/USDT to trade it alone. Much of the
long-run profit comes from the 2019–21 bull market: expect losing or flat years.

Rules (closed daily candles only)
---------------------------------
In market : close > SMA50, close > SMA100 and close > SMA200.
Out       : any of the three is lost.
Size      : `allocation` of the account (default 95%), split equally between
            the coins. As for every strategy, a drift of less than 20% from
            that size is left alone, and a coin is sold at once if it falls
            25% below its average purchase price.
"""
import os
from typing import Optional

import pandas as pd

from .portfolio_strategy import MAX_GROSS, Panel, PortfolioStrategy

DEFAULT_SYMBOLS = ("BTC/USDT", "ETH/USDT")


def _env_allocation() -> float:
    try:
        return min(max(float(os.getenv("BTC_TREND_ALLOCATION", "0.95")), 0.0), MAX_GROSS)
    except ValueError:
        return 0.95


def _env_symbols() -> tuple[str, ...]:
    names = os.getenv("BTC_TREND_SYMBOLS", "").upper().split(",")
    return tuple(dict.fromkeys(s.strip() for s in names if s.strip())) or DEFAULT_SYMBOLS


class BtcTrendStrategy(PortfolioStrategy):
    top_n = None

    def __init__(self, sma_periods: tuple[int, ...] = (50, 100, 200), allocation: Optional[float] = None,
                 symbols: Optional[tuple[str, ...]] = None):
        self.symbols = tuple(symbols or _env_symbols())
        super().__init__("+".join(s.split("/")[0] for s in self.symbols) + " Trend")
        self.sma_periods = sma_periods
        self.allocation = _env_allocation() if allocation is None else allocation

    def weights_history(self, panel: Panel) -> pd.DataFrame:
        """Coins that are not in the panel take no share: a test of Bitcoin alone puts everything into it."""
        close = panel["close"]
        traded = [s for s in self.symbols if s in close]
        up = pd.DataFrame(True, index=close.index, columns=traded)
        for period in self.sma_periods:
            up &= close[traded] > close[traded].rolling(period).mean()
        return (up * self.allocation / max(len(traded), 1)).reindex(columns=close.columns, fill_value=0.0)
