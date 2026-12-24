"""Full daily Binance history for the portfolio strategies' coin universe.

The universe deliberately includes coins that later collapsed, were delisted or
faded (LUNA, FTT, EOS, NEO, ...). Testing only today's winners would inflate
every result (survivorship bias).
"""
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Iterable, Optional

import httpx
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

KLINES_URL = "https://api.binance.com/api/v3/klines"
DAY_MS = 86_400_000
UNIVERSE = (
    "BTC ETH BNB XRP ADA SOL DOGE DOT AVAX MATIC POL LTC LINK BCH TRX ATOM ETC XLM EOS UNI FIL "
    "LUNA FTT NEAR APT ARB OP SHIB ICP AAVE ALGO VET XTZ NEO DASH ZEC IOTA ONT QTUM SUI TON PEPE "
    "HBAR WAVES SUSHI"
).split()
# No longer tradable (or the ticker now belongs to another coin): history only
HISTORY_ONLY = frozenset({"MATIC", "EOS", "LUNA", "FTT", "TON", "WAVES"})
LIVE_SYMBOLS = tuple(f"{c}/USDT" for c in UNIVERSE if c not in HISTORY_ONLY)


class DownloadError(RuntimeError):
    pass


def download_daily(coin: str) -> pd.DataFrame:
    rows, start = [], 1_483_228_800_000   # 2017-01-01
    with httpx.Client(timeout=30) as client:
        while True:
            response = client.get(KLINES_URL, params={
                "symbol": f"{coin}USDT", "interval": "1d", "startTime": start, "limit": 1000})
            response.raise_for_status()
            batch = response.json()
            rows += batch
            if len(batch) < 1000:
                break
            start = batch[-1][0] + 1
            time.sleep(0.1)
    now_ms = time.time() * 1000
    rows = [r for r in rows if r[0] + DAY_MS <= now_ms]      # closed candles only
    frame = pd.DataFrame([[*r[:6], r[7]] for r in rows],
                         columns=["timestamp", "open", "high", "low", "close", "volume", "quote_volume"])
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], unit="ms")
    frame = frame.astype({c: float for c in frame.columns if c != "timestamp"})
    return _first_listing(frame)


def _first_listing(frame: pd.DataFrame) -> pd.DataFrame:
    """Cut the series where a ticker was reused for a different coin (LUNA in
    May 2022): the jump between the two is not a return anyone earned."""
    if len(frame) < 2:
        return frame
    gap = frame["timestamp"].diff() > pd.Timedelta(days=7)
    jump = frame["close"].pct_change() > 9
    breaks = np.flatnonzero((gap | jump).to_numpy())
    return frame.iloc[:breaks[0]] if len(breaks) else frame


def download_universe(coins: Iterable[str] = UNIVERSE) -> dict[str, pd.DataFrame]:
    """{symbol: daily candles}. Raises if any download fails: a missing coin changes which ones count as
    the most traded, so the results would be wrong without anyone noticing."""
    failed: list[str] = []

    def download(coin: str) -> Optional[pd.DataFrame]:
        for attempt in range(3):
            try:
                return download_daily(coin)
            except httpx.HTTPError as exc:
                if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 400:
                    logger.warning("Binance has no prices of %s any more", coin)
                    return None
                logger.warning("Download of %s failed: %s", coin, type(exc).__name__)
                time.sleep(1 + attempt)
        failed.append(coin)
        return None

    coins = list(coins)
    with ThreadPoolExecutor(6) as pool:
        frames = dict(zip(coins, pool.map(download, coins)))
    if failed:
        raise DownloadError(f"Binance did not send the prices of {', '.join(sorted(failed))}. Please try again.")
    return {f"{coin}/USDT": frame for coin, frame in frames.items() if frame is not None and len(frame)}
