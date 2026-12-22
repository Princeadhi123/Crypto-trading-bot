"""Reference portfolios every strategy has to beat."""
import pandas as pd

from engine.strategies.portfolio_strategy import MAX_GROSS, Panel, universe_mask


def buy_and_hold(panel: Panel, symbols: list[str]) -> pd.DataFrame:
    close = panel["close"]
    weights = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    weights[symbols] = MAX_GROSS / len(symbols)
    return weights


def equal_weight_universe(panel: Panel, top_n: int = 20) -> pd.DataFrame:
    mask = universe_mask(panel, top_n)
    return mask.astype(float).div(mask.sum(axis=1).clip(lower=1), axis=0) * MAX_GROSS


def btc_eth_trend(panel: Panel) -> pd.DataFrame:
    """The bot's current strategy: hold each coin above its 50, 100 and 200-day SMAs."""
    close = panel["close"][["BTC/USDT", "ETH/USDT"]]
    up = pd.concat([close > close.rolling(n).mean() for n in (50, 100, 200)]).groupby(level=0).min()
    return (up.astype(float) * 0.475).reindex(columns=panel["close"].columns, fill_value=0.0)
