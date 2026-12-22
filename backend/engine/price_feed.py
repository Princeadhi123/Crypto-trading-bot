"""Live prices from Binance's public stream, about one update per second per coin.

If the stream fails, prices are fetched by normal requests every few seconds until it is
back. Needs no API key and runs whether or not the bot is trading.
"""
import asyncio
import json
import logging
from typing import Callable, Iterable

import websockets

logger = logging.getLogger(__name__)

STREAM_URL = "wss://stream.binance.com:9443/stream?streams="
# Shown first on the dashboard, in this order
DASHBOARD_SYMBOLS = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT", "XRP/USDT", "DOGE/USDT", "AVAX/USDT", "POL/USDT"]
SILENCE_SECONDS = 10     # BTC trades every second, so silence means a dead connection
RETRY_SECONDS = 3        # also keeps the fallback requests under Binance's rate limit


def wanted_symbols(extra: Iterable[str]) -> list[str]:
    """Dashboard coins first, then the coins the bot needs."""
    return list(dict.fromkeys(DASHBOARD_SYMBOLS + sorted(extra)))


async def fetch_once(exchange, symbols: list[str], prices: dict[str, float]) -> None:
    tickers = await exchange.fetch_tickers(symbols)
    for symbol in symbols:
        last = tickers.get(symbol, {}).get("last")
        if last:
            prices[symbol] = float(last)


async def stream(symbols: list[str], prices: dict[str, float], still_wanted: Callable[[], bool]) -> None:
    """Write streamed prices into `prices` until the wanted coins change. Raises if the stream fails."""
    names = {symbol.replace("/", ""): symbol for symbol in symbols}
    url = STREAM_URL + "/".join(f"{name.lower()}@miniTicker" for name in names)
    async with websockets.connect(url, open_timeout=10) as connection:
        logger.info("Live price stream connected (%d coins)", len(symbols))
        while still_wanted():
            message = json.loads(await asyncio.wait_for(connection.recv(), SILENCE_SECONDS))
            ticker = message.get("data", {})
            symbol, price = names.get(ticker.get("s")), float(ticker.get("c") or 0)
            if symbol and price > 0:
                prices[symbol] = price


async def run(exchange, prices: dict[str, float], extra_symbols: Callable[[], Iterable[str]]) -> None:
    """Keep `prices` current until cancelled."""
    while True:
        symbols = wanted_symbols(extra_symbols())
        try:
            await fetch_once(exchange, symbols, prices)      # quiet coins may not stream for a while
        except Exception as exc:
            logger.warning("Live price request failed: %s", exc)
        try:
            await stream(symbols, prices, lambda: wanted_symbols(extra_symbols()) == symbols)
        except Exception as exc:
            logger.warning("Live price stream interrupted, retrying: %s: %s", type(exc).__name__, exc)
            await asyncio.sleep(RETRY_SECONDS)
