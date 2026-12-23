"""
BTC+ETH Trend Mix: half of the money follows BTC+ETH Trend, half the 50-day rule.

For Bitcoin and Ethereum separately (half of the account each):
    above its 50, 100 and 200-day averages  -> full size
    above its 50-day average only           -> half size
    below its 50-day average                -> cash

The 50-day rule gets back in sooner after a fall, but alone it had much larger
drops: 40% over 5 years, against 30% for the mix. Tests and limits: research/trend_mix.py and research/README.md. The rule
was chosen after seeing these same years, so the backtest may flatter it.
"""
import pandas as pd

from .btc_trend_strategy import DEFAULT_SYMBOLS, BtcTrendStrategy
from .portfolio_strategy import Panel, PortfolioStrategy

FAST_DAYS = 50


class TrendMixStrategy(PortfolioStrategy):
    top_n = None                 # always the same two coins, no monthly pick

    def __init__(self, fast_days: int = FAST_DAYS):
        super().__init__("BTC+ETH Trend Mix")
        self.symbols = tuple(DEFAULT_SYMBOLS.split(","))
        self.halves = (BtcTrendStrategy(symbols=self.symbols),
                       BtcTrendStrategy(sma_periods=(fast_days,), symbols=self.symbols))

    def weights_history(self, panel: Panel) -> pd.DataFrame:
        # A coin without prices keeps its share in cash instead of giving it to the other one
        close = panel["close"].reindex(columns=list(self.symbols))
        mixed = sum(half.weights_history({"close": close}) for half in self.halves) / len(self.halves)
        return mixed.reindex(columns=panel["close"].columns, fill_value=0.0)
