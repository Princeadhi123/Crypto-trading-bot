"""
Can hourly trading beat BTC+ETH Trend? Eight common kinds of rules in 308 versions, buying only and also selling short.

Each kind's settings are chosen on 2019-2022 (highest Sharpe) and judged on 2023-2026. A signal at the close of an hour is
traded at that price and earns from the next hour. Writes research/results_hourly.json and the table on the Research Notes page.

    python -m research.hourly            # the first run downloads hourly prices from Binance's public archive (about a minute)
"""
import io
import json
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).parent
CACHE = HERE / "cache" / "hourly.pkl"
PAGE = HERE.parents[1] / "frontend" / "src" / "data" / "hourly.json"

COINS = ["BTC", "ETH", "BNB", "XRP", "LTC", "ADA", "TRX", "ETC", "LINK", "NEO"]   # large on Binance in early 2019
SETS = {"BTC+ETH": ["BTC", "ETH"], "10 coins": COINS}
TRAIN = ("2019-01-01", "2022-12-31 23:00")
TEST = ("2023-01-01", "2026-12-23 23:00")
ALLOCATION, COST = 0.95, 0.0015          # 0.10% fee and 0.05% slippage for each buy or sell
SHORT_FEE = 0.0001 / 8                   # borrowing for a short: 0.01% every 8 hours


def _download(job):
    coin, kind, when = job
    url = f"https://data.binance.vision/data/spot/{kind}/klines/{coin}USDT/1h/{coin}USDT-1h-{when}.zip"
    for attempt in range(4):
        try:
            archive = zipfile.ZipFile(io.BytesIO(urllib.request.urlopen(url, timeout=30).read()))
            rows = pd.read_csv(archive.open(archive.namelist()[0]), header=None, usecols=range(5))
            rows = rows[pd.to_numeric(rows[0], errors="coerce").notna()].astype(float)
            rows[0] = rows[0].where(rows[0] < 1e14, rows[0] // 1000)      # newer files count in microseconds
            return coin, rows
        except urllib.error.HTTPError as error:
            if error.code == 404:                                         # not listed yet
                return coin, None
        except OSError:
            pass
        time.sleep(1 + attempt)
    raise RuntimeError(f"could not download {url}")


def load() -> dict:
    if CACHE.exists():
        return pd.read_pickle(CACHE)
    months = pd.period_range("2018-06", "2026-11", freq="M").astype(str)
    days = pd.date_range("2026-12-01", "2026-12-23").strftime("%Y-%m-%d")
    jobs = [(c, "monthly", m) for c in COINS for m in months] + [(c, "daily", d) for c in COINS for d in days]
    parts = {c: [] for c in COINS}
    with ThreadPoolExecutor(24) as pool:
        for coin, rows in pool.map(_download, jobs):
            if rows is not None:
                parts[coin].append(rows)
    prices = {}
    for coin, frames in parts.items():
        f = pd.concat(frames)
        f.index = pd.to_datetime(f[0], unit="ms")
        prices[coin] = f[~f.index.duplicated()].sort_index()[[1, 2, 3, 4]].set_axis(["open", "high", "low", "close"], axis=1)
    CACHE.parent.mkdir(exist_ok=True)
    pd.to_pickle(prices, CACHE)
    return prices


class Market:
    """The hourly prices and the rules. Each rule returns when it is long and when it would be short (0 or 1)."""

    def __init__(self, prices: dict):
        index = prices["BTC"].index
        table = {k: pd.DataFrame({c: prices[c][k] for c in COINS}).reindex(index) for k in ("open", "high", "low", "close")}
        self.close, self.high, self.low = table["close"].ffill(), table["high"], table["low"]
        self.returns = self.close.pct_change().fillna(0)
        day = index.normalize()
        self.day_open = table["open"].groupby(day).transform("first")
        self.yesterday_range = (self.high.groupby(day).max() - self.low.groupby(day).min()).shift(1).reindex(day).set_axis(index)
        self.hour = pd.DataFrame(np.repeat(index.hour.values[:, None], len(COINS), 1), index, COINS)
        self.rules = {
            "Buy at a new high": (self.new_high, [(12,), (24,), (48,), (72,), (120,), (168,)]),
            "Two moving averages": (self.averages, [(5, 20), (10, 50), (12, 26), (20, 100), (24, 72), (24, 168), (50, 200)]),
            "Dip in a rising market": (self.bollinger, [(n, k) for n in (20, 48, 96) for k in (1.5, 2, 2.5, 3)]),
            "Breakout, sold the same day": (self.breakout, [(k,) for k in (0.3, 0.5, 0.7, 1.0)]),
            "Buy after a sharp fall": (self.rsi, [(n, low) for n in (4, 7, 14) for low in (15, 20, 25, 30)]),
            "The morning decides the day": (self.morning, [(h, k) for h in (4, 8, 12, 16) for k in (0, 0.01, 0.02)]),
            "Buy what just rose": (self.momentum, [(6,), (12,), (24,), (48,), (72,), (168,)]),
            "The same hours every day": (self.fixed_hours, [(h, k) for h in range(0, 24, 2) for k in (2, 4, 8)]),
        }

    def _hold(self, enter, leave):
        held = np.where(enter, 1.0, np.where(leave, 0.0, np.nan))
        return pd.DataFrame(held, self.close.index, self.close.columns).ffill().fillna(0)

    def new_high(self, n):
        c, h, l = self.close, self.high, self.low
        return (self._hold(c >= h.rolling(n).max().shift(1), c <= l.rolling(n // 2).min().shift(1)),
                self._hold(c <= l.rolling(n).min().shift(1), c >= h.rolling(n // 2).max().shift(1)))

    def averages(self, fast, slow):
        slow_avg = self.close.rolling(slow).mean()
        up, known = self.close.rolling(fast).mean() > slow_avg, slow_avg.notna()
        return (up & known) * 1.0, (~up & known) * 1.0

    def bollinger(self, n, k):
        z = (self.close - self.close.rolling(n).mean()) / self.close.rolling(n).std()
        rising = self.close > self.close.rolling(24 * 50).mean()
        return self._hold((z < -k) & rising, (z > 0) | ~rising), self._hold((z > k) & ~rising, (z < 0) | rising)

    def breakout(self, k):
        last, step = self.hour == 23, k * self.yesterday_range
        return (self._hold((self.close > self.day_open + step) & ~last, last),
                self._hold((self.close < self.day_open - step) & ~last, last))

    def rsi(self, n, low):
        change = self.close.diff()
        gain = change.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
        loss = (-change.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
        value = 100 - 100 / (1 + gain / loss)
        return self._hold(value < low, value > 50), self._hold(value > 100 - low, value < 50)

    def morning(self, hours, k):
        move, decide, last = self.close / self.day_open - 1, self.hour == hours - 1, self.hour == 23
        return (self._hold(decide & (move > k), last | (decide & ~(move > k))),
                self._hold(decide & (move < -k), last | (decide & ~(move < -k))))

    def momentum(self, n):
        move = self.close / self.close.shift(n) - 1
        return (move > 0) * 1.0, (move < 0) * 1.0

    def fixed_hours(self, start, length):
        return ((self.hour - start) % 24 < length) * 1.0, None

    def btc_trend(self):
        """The bot's daily rule, on the same prices and with the same costs"""
        daily = self.close.resample("D").last()
        up = np.logical_and.reduce([daily > daily.rolling(n).mean() for n in (50, 100, 200)]).astype(float)
        up = pd.DataFrame(up, daily.index + pd.Timedelta("23h"), daily.columns)
        return up.reindex(self.close.index).ffill().fillna(0)

    def account(self, position, coins, cost=COST):
        """Hourly returns of an account that gives every coin the same share, and how much of it was traded each hour"""
        position = position[coins].where(self.close[coins].notna(), 0)
        held = position.shift(1).fillna(0)
        earned = (held * self.returns[coins]).mean(axis=1) - held.clip(upper=0).abs().mean(axis=1) * SHORT_FEE
        traded = position.diff().abs().fillna(0).mean(axis=1)
        return ALLOCATION * (earned - cost * traded), traded


def summary(returns, period):
    r = returns.loc[period[0]:period[1]]
    equity = (1 + r).cumprod()
    daily = equity.resample("D").last().pct_change().dropna()
    return {"return_pct": round(float(equity.iloc[-1] - 1) * 100, 2),
            "drop_pct": round(float((equity / equity.cummax().clip(lower=1) - 1).min()) * 100, 2),
            "sharpe": round(float(daily.mean() / daily.std()) * 365 ** 0.5, 3) if daily.std() else 0.0}


def main():
    market, versions = Market(load()), []
    for rule, (positions, grid) in market.rules.items():
        for args in grid:
            long, short = positions(*args)
            for mode in ("buy only", "also short") if short is not None else ("buy only",):
                position = long if mode == "buy only" else long - short
                for name, coins in SETS.items():
                    returns, traded = market.account(position, coins)
                    free, _ = market.account(position, coins, cost=0)
                    versions.append({"rule": rule, "settings": args, "mode": mode, "coins": name,
                                     "train": summary(returns, TRAIN), "test": summary(returns, TEST),
                                     "test_without_costs_pct": summary(free, TEST)["return_pct"],
                                     "trades_per_coin": round(float(traded.loc[TEST[0]:TEST[1]].sum()) / 2)})
    chosen = {}
    for v in versions:
        key = (v["rule"], v["mode"], v["coins"])
        if key not in chosen or v["train"]["sharpe"] > chosen[key]["train"]["sharpe"]:
            chosen[key] = v
    compare = {}                         # holding buys once, before the period starts
    for name, position in {"btc_trend": market.btc_trend(), "hold": market.close * 0 + 1}.items():
        returns, traded = market.account(position, SETS["BTC+ETH"])
        compare[name] = {"train": summary(returns, TRAIN), "test": summary(returns, TEST),
                         "trades_per_coin": round(float(traded.loc[TEST[0]:TEST[1]].sum()) / 2) or 1}
    tests = [v["test"]["return_pct"] for v in versions]
    counts = {"versions": len(versions), "lost_money": sum(bool(t <= 0) for t in tests),
              "made_money_without_costs": sum(bool(v["test_without_costs_pct"] > 0) for v in versions),
              "beat_btc_trend": sum(bool(t > compare["btc_trend"]["test"]["return_pct"]) for t in tests),
              "beat_holding": sum(bool(t > compare["hold"]["test"]["return_pct"]) for t in tests)}
    rows = sorted((v for v in chosen.values() if v["mode"] == "buy only" and v["coins"] == "BTC+ETH"),
                  key=lambda v: -v["test"]["return_pct"])

    (HERE / "results_hourly.json").write_text(json.dumps(
        {"train": TRAIN, "test": TEST, "counts": counts, "compare": compare, "chosen": list(chosen.values()), "versions": versions},
        separators=(",", ":")).replace('{"rule"', '\n{"rule"') + "\n", encoding="utf-8")
    PAGE.write_text(json.dumps({"counts": counts, "compare": compare, "rules": rows}, indent=1) + "\n", encoding="utf-8")

    print(counts)
    for name, v in [*compare.items(), *((f"{v['rule']} {v['settings']} {v['mode']} {v['coins']}", v) for v in chosen.values())]:
        print(f"{name:62s} 2019-22 {v['train']['return_pct']:>7}%  2023-26 {v['test']['return_pct']:>6}%  "
              f"drop {v['test']['drop_pct']:>6}%  trades per coin {v['trades_per_coin']}")


if __name__ == "__main__":
    main()
