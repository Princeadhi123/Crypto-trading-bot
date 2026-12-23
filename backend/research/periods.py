"""Every strategy and other well-known trend rules over the Backtesting Lab's periods, plus: from which
start dates did holding Bitcoin beat BTC+ETH Trend?

    python -m research.data          # newest candles first
    python -m research.periods       # about 2 minutes; writes results_periods.json and the two pages' data

Same prices, costs and limits as the Lab: 0.10% fee + 0.05% slippage, 25% emergency stop, and at most
10% of a coin's daily volume per trade in tests that start before September 2018. The other rules were
not tuned: each uses its usual textbook numbers and the same 95% of the account.
"""
import json
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from pathlib import Path

import pandas as pd

from engine import early_history
from engine.portfolio_backtester import performance, simulate
from engine.strategies.btc_trend_strategy import BtcTrendStrategy
from engine.strategies.donchian_strategy import DonchianEnsembleStrategy, donchian_score
from engine.strategies.encoder_strategy import EncoderFilterStrategy
from engine.strategies.llm_strategy import LLMOverseerStrategy
from engine.strategies.portfolio_strategy import panel_from_frames, realized_vol, universe_mask
from research import baselines
from research.data import CACHE_DIR

PERIODS = {"1y": 365, "5y": 1825, "10y": 3650, "13y": 4745, "all": None}     # the Lab's buttons
ALLOCATION = 0.95
PAIR = ["BTC/USDT", "ETH/USDT"]
LENGTHS = (1, 3, 5, 10)                                     # years held, from every start month
ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).with_name("results_periods.json")
DASHBOARD = ROOT / "frontend" / "src" / "data" / "periods.json"     # Research Notes page
SITE = ROOT / "docs" / "periods.js"                         # public results page


def on_coins(rule, coins=PAIR):
    """A yes/no rule per coin -> an equal share of the account for each coin that says yes."""
    def weights(panel):
        close = panel["close"]
        signal = rule(close[coins]).astype(float)
        return (signal * ALLOCATION / len(coins)).reindex(columns=close.columns, fill_value=0.0)
    return weights


def above(*days):
    return lambda close: sum((close > close.rolling(n).mean()).astype(int) for n in days) == len(days)


def ema(close, days):
    return close.ewm(span=days, min_periods=days, adjust=False).mean()


def macd(close):
    line = ema(close, 12) - ema(close, 26)
    return line > line.ewm(span=9, min_periods=9, adjust=False).mean()


def breakout(entry, leave):
    """Buy at the highest close of `entry` days, sell at the lowest close of `leave` days."""
    def rule(close):
        buy = close >= close.rolling(entry).max()
        sell = close <= close.rolling(leave).min()
        state = pd.DataFrame(float("nan"), index=close.index, columns=close.columns)
        return state.mask(buy, 1.0).mask(sell, 0.0).ffill().fillna(0.0)
    return rule


def trend_on_top_coins(panel, top_n=10):
    mask = universe_mask(panel, top_n)
    return (above(50, 100, 200)(panel["close"]) & mask).astype(float) * ALLOCATION / top_n


def volatility_target(panel, top_n=10, target=0.40):
    """Each coin above its 50-day average, smaller when it swings more."""
    mask = universe_mask(panel, top_n)
    size = (target / realized_vol(panel["close"], 30)).clip(upper=1.0)
    return ((above(50)(panel["close"]) & mask) * size).fillna(0.0) * ALLOCATION / top_n


def rotation(panel, keep=3, days=90):
    """Every Sunday, move into the coins that rose the most over the last 90 days."""
    momentum = panel["close"].pct_change(days, fill_method=None).where(universe_mask(panel, 20))
    picked = (momentum.rank(axis=1, ascending=False) <= keep) & (momentum > 0)
    weekly = picked[picked.index.dayofweek == 6].astype(float)
    return weekly.reindex(panel["close"].index).ffill().fillna(0.0) * ALLOCATION / keep


STRATEGIES = {
    "btc_trend": ("BTC+ETH Trend", lambda p: BtcTrendStrategy(symbols=tuple(PAIR)).weights_history(
        {"close": p["close"][PAIR]}).reindex(columns=p["close"].columns, fill_value=0.0)),
    "donchian": ("Donchian Ensemble", lambda p: DonchianEnsembleStrategy().weights_history(p)),
    "llm": ("LLM Overseer", lambda p: LLMOverseerStrategy().weights_history(p)),
    "llm_rules": ("LLM Overseer without the LLM", lambda p: DonchianEnsembleStrategy(
        top_n=LLMOverseerStrategy().top_n).weights_history(p)),
    "encoder": ("Encoder Filter", lambda p: EncoderFilterStrategy().weights_history(p)),
}
RULES = {
    "btc_only": ("Same rule, Bitcoin only", on_coins(above(50, 100, 200), PAIR[:1])),
    "top10": ("Same rule, top 10 coins", trend_on_top_coins),
    "sma50": ("Above the 50-day average", on_coins(above(50))),
    "sma100": ("Above the 100-day average", on_coins(above(100))),
    "sma200": ("Above the 200-day average", on_coins(above(200))),
    "golden": ("Golden cross (50-day above 200-day)", on_coins(
        lambda c: c.rolling(50).mean() > c.rolling(200).mean())),
    "ema": ("EMA 20 above 50, price above 200", on_coins(
        lambda c: (ema(c, 20) > ema(c, 50)) & (c > ema(c, 200)))),
    "macd": ("MACD crossover", on_coins(macd)),
    "break20": ("20-day breakout, 10-day exit", on_coins(breakout(20, 10))),
    "break55": ("55-day breakout, 20-day exit", on_coins(breakout(55, 20))),
    "donchian_pair": ("Nine breakout rules, BTC+ETH", on_coins(lambda c: donchian_score(c))),
    "mom90": ("Higher than 90 days ago", on_coins(lambda c: c > c.shift(90))),
    "mom365": ("Higher than a year ago", on_coins(lambda c: c > c.shift(365))),
    "voltarget": ("Top 10 above 50-day average, calmer coins larger", volatility_target),
    "rotation": ("Coin rotation (3 strongest of 20)", rotation),
}
HOLDS = {
    "hold_btc": ("Hold Bitcoin", lambda p: on_coins(lambda c: c.notna(), PAIR[:1])(p) / ALLOCATION),
    "hold_top20": ("Hold the top 20 equally", baselines.equal_weight_universe),
}


@lru_cache(maxsize=None)
def panels():
    frames = {f"{p.stem}/USDT": pd.read_parquet(p) for p in sorted(CACHE_DIR.glob("*.parquet"))}
    recent, early = panel_from_frames(frames), early_history.load_early_panel()     # as in the Lab
    joined = {name: early_history.join(early[name], recent[name]) for name in recent}
    return recent, early, joined


def run(weights, start, end=None, hold=False):
    joined = panels()[2]
    share = early_history.MAX_VOLUME_SHARE if start < early_history.BINANCE_ERA else None
    return simulate(weights, joined, start, end, stop_pct=0 if hold else 25,
                    threshold=0.02 if hold else 0.20, max_volume_share=share)


@lru_cache(maxsize=None)
def history(rule):
    """Weights since 2010. Recent years use Binance prices only, however long the test is."""
    recent, early, _ = panels()
    return early_history.join(rule(early), rule(recent)).fillna(0.0)


def starts():
    last = panels()[2]["close"].index[-1]
    return {name: max(last - pd.Timedelta(days=days), early_history.FIRST_PRICE) if days else early_history.FIRST_PRICE
            for name, days in PERIODS.items()}


def measure(result):
    metrics = performance(result.equity)
    return {"return_pct": round(metrics["return_pct"], 1), "drop_pct": round(metrics["max_drawdown_pct"], 1),
            "sharpe": round(metrics["sharpe"], 2), "trades": len(result.trades)}


def test_one(key):
    if key == "live_mix":                                   # what the live bot does: the average of its four
        name = "All four together (live setup)"
        weights = sum(history(STRATEGIES[k][1]) for k in ("btc_trend", "donchian", "llm", "encoder")) / 4
    else:
        name, rule = {**STRATEGIES, **RULES, **HOLDS}[key]
        weights = history(rule)
    row = {"name": name}
    for period, start in starts().items():
        result = run(weights, start, hold=key == "hold_btc")
        row[period] = measure(result)
        if period == "13y":
            by_year = result.equity.groupby(result.equity.index.year).last().pct_change().dropna() * 100
            row["by_year_pct"] = {str(year): round(float(change), 1) for year, change in by_year.items()}
    return key, row


def test_month(month):
    """BTC+ETH Trend and holding Bitcoin from this day until now, and after 1, 3, 5 and 10 years."""
    books = [history(STRATEGIES["btc_trend"][1])[PAIR], history(HOLDS["hold_btc"][1])[PAIR]]
    values = [run(weights, month, hold=i == 1).equity / 10_000 for i, weights in enumerate(books)]
    ends = {"now": values[0].index[-1], **{str(y): month + pd.DateOffset(years=y) for y in LENGTHS}}
    return month, {name: [float(v[end]) for v in values] for name, end in ends.items() if end in values[0].index}


def main():
    keys = [*STRATEGIES, "live_mix", *RULES, *HOLDS]
    last = panels()[2]["close"].index[-1]
    months = [early_history.FIRST_PRICE, *pd.date_range("2010-08-01", last - pd.Timedelta(days=364), freq="MS")]
    with ProcessPoolExecutor(max_workers=6) as pool:
        rows = pool.map(test_one, keys)
        by_month = list(pool.map(test_month, months, chunksize=8))
        rows = dict(rows)
    windows = {}
    for years in map(str, LENGTHS):
        won = [trend > hold for trend, hold in (ends[years] for _, ends in by_month if years in ends)]
        windows[years] = {"tests": len(won), "trend_won": sum(won)}
    report = {
        "last_day": f"{last:%Y-%m-%d}", "starts": {k: f"{v:%Y-%m-%d}" for k, v in starts().items()}, "results": rows,
        "by_start_month": [[f"{m:%Y-%m-%d}", *(float(f"{v:.4g}") for v in ends["now"])] for m, ends in by_month],
        "windows": windows, "groups": {"strategies": [*STRATEGIES, "live_mix"], "rules": [*RULES], "holds": [*HOLDS]}}
    text = json.dumps(report, separators=(",", ":"))
    OUTPUT.write_text(text.replace('},"', '},\n"') + "\n", encoding="utf-8")
    DASHBOARD.write_text(text + "\n", encoding="utf-8")
    SITE.write_text(f"window.PERIODS={text};\n", encoding="utf-8")
    for row in rows.values():
        print(f"{row['name'][:46]:46s}", *(f"{row[p]['return_pct']:>14,.0f}% {row[p]['drop_pct']:>4.0f}" for p in PERIODS))
    print(json.dumps(windows))


if __name__ == "__main__":
    main()
