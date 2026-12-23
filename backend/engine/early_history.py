"""Daily prices from before Binance existed, for backtests back to Bitcoin's first market price.

Bitcoin started on 3 January 2009 but had no market price until 18 July 2010. Binance opened in
August 2017, and the strategies need a year of history, so everything before BINANCE_ERA comes from
Coin Metrics' free community data (closing price and reported volume per day, no highs or lows).

The coins are every one Coin Metrics priced before September 2017, stablecoins aside, including those
that later faded: picking only today's survivors would inflate the results.

The data covers a closed period, so it is downloaded once and kept in backend/data.
"""
import csv
import gzip
import io
import logging
import os
import time
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from engine.strategies.portfolio_strategy import Panel

logger = logging.getLogger(__name__)

URL = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
CACHE_FILE = Path(__file__).resolve().parents[1] / "data" / "early_prices.csv.gz"
FIRST_PRICE = pd.Timestamp("2010-07-18")
BINANCE_ERA = pd.Timestamp("2018-09-01")        # from here on, only Binance prices are used
MAX_VOLUME_SHARE = 0.10                         # in early 2011 all Bitcoin trading was about $4,600 a day
COINS = (
    "btc ltc doge vtc dash xmr maid xrp bts dgb xem eth sc xlm dcr lsk steem etc rep zec waves gnt mln rlc "
    "gno bnt snt oax adx dent bnb neo omg pro qtum bch gas zrx dnt mana wtc ant"
).split()
FIELDS = ("day", "coin", "close", "quote_volume")


class EarlyHistoryError(RuntimeError):
    pass


def _download() -> list[tuple]:
    rows, params = [], {
        "assets": ",".join(COINS), "metrics": "PriceUSD,volume_reported_spot_usd_1d", "frequency": "1d",
        "end_time": f"{BINANCE_ERA - pd.Timedelta(days=1):%Y-%m-%d}", "page_size": 10000, "paging_from": "start"}
    with httpx.Client(timeout=60) as client:
        while True:
            response = client.get(URL, params=params)
            response.raise_for_status()
            body = response.json()
            rows += [(r["time"][:10], r["asset"].upper(), r["PriceUSD"], r.get("volume_reported_spot_usd_1d") or "")
                     for r in body["data"] if r.get("PriceUSD")]
            if not body.get("next_page_token"):
                return rows
            params["next_page_token"] = body["next_page_token"]
            time.sleep(0.7)                                 # free tier: 10 requests per 6 seconds


def _load_rows() -> pd.DataFrame:
    if not CACHE_FILE.exists():
        try:
            rows = _download()
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise EarlyHistoryError("Prices from before Binance could not be downloaded from Coin Metrics "
                                    f"({type(exc).__name__}). Try again later, or test a shorter period.") from exc
        text = io.StringIO()
        csv.writer(text).writerows([FIELDS, *rows])
        CACHE_FILE.parent.mkdir(exist_ok=True)
        partial = CACHE_FILE.with_suffix(f".{os.getpid()}.tmp")     # two backtests may start together
        partial.write_bytes(gzip.compress(text.getvalue().encode()))
        partial.replace(CACHE_FILE)
        logger.info("Saved %d early daily prices", len(rows))
    return pd.read_csv(CACHE_FILE, parse_dates=["day"])


def join(early: pd.DataFrame, binance: pd.DataFrame) -> pd.DataFrame:
    """Early rows, then Binance rows. Coins that only one side knows are empty on the other."""
    return pd.concat([early.loc[:BINANCE_ERA - pd.Timedelta(days=1)], binance.loc[BINANCE_ERA:]])


def load_early_panel() -> Panel:
    """Same shape as the Binance panel, ending the day before BINANCE_ERA."""
    rows = _load_rows()
    days = pd.date_range(rows["day"].min(), BINANCE_ERA - pd.Timedelta(days=1), freq="D")

    def table(field: str) -> pd.DataFrame:
        frame = rows.pivot(index="day", columns="coin", values=field).reindex(days).astype(float)
        return frame.rename(columns=lambda coin: f"{coin}/USDT").rename_axis(index=None, columns=None)

    close = table("close")
    opened = close.shift(1).fillna(close)
    # No intraday prices: a day's range runs from the previous close to this one
    return {"open": opened.where(close.notna()), "high": np.maximum(opened, close), "low": np.minimum(opened, close),
            "close": close, "quote_volume": table("quote_volume")}
