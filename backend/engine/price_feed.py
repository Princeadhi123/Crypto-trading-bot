"""Live prices from Binance's public stream, about one update per second per coin.

If the stream fails, prices are fetched by normal requests every few seconds until it is
back. Needs no API key and runs whether or not the bot is trading.
"""
import asyncio
import json
import logging
from typing import Callable, Iterable

import ccxt.async_support as ccxt
import websockets

logger = logging.getLogger(__name__)

STREAM_URL = "wss://stream.binance.com:9443/stream?streams="
# Shown first on the dashboard, in this order
DASHBOARD_SYMBOLS = ["BTC/USDT", "ETH/USDT", "BNB/USDT", "SOL/USDT", "XRP/USDT", "DOGE/USDT"]
SILENCE_SECONDS = 10     # BTC trades every second, so silence means a dead connection
RETRY_SECONDS = 3        # also keeps the fallback requests under Binance's rate limit


def wanted_symbols(extra: Iterable[str]) -> list[str]:
    """Dashboard coins first, then the coins the bot needs."""
    return list(dict.fromkeys(DASHBOARD_SYMBOLS + sorted(extra)))


def public_binance() -> ccxt.Exchange:
    """Binance without an API key. Only its spot market: loading the futures as well takes longer."""
    return ccxt.binance({"enableRateLimit": True,
                         "options": {"defaultType": "spot", "fetchMarkets": {"types": ["spot"]}}})


async def fetch_prices(exchange: ccxt.Exchange, symbols: list[str]) -> dict[str, float]:
    """Current prices in one request. Coins without a price are left out."""
    if not symbols:
        return {}
    try:
        tickers = await exchange.fetch_tickers(symbols)
    except ccxt.BadSymbol:
        # One coin the exchange has removed makes the whole request fail
        await exchange.load_markets(True)
        known = [s for s in symbols if s in exchange.markets]
        logger.warning("Not on the exchange: %s", ", ".join(s for s in symbols if s not in known))
        tickers = await exchange.fetch_tickers(known) if known else {}
    return {s: float(tickers[s]["last"]) for s in symbols if tickers.get(s, {}).get("last")}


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


async def run(exchange: ccxt.Exchange, prices: dict[str, float], extra_symbols: Callable[[], Iterable[str]]) -> None:
    """Keep `prices` current until cancelled."""
    while True:
        symbols = wanted_symbols(extra_symbols())
        try:
            prices.update(await fetch_prices(exchange, symbols))      # quiet coins may not stream for a while
        except Exception as exc:
            logger.warning("Live price request failed: %s", exc)
        try:
            await stream(symbols, prices, lambda: wanted_symbols(extra_symbols()) == symbols)
        except Exception as exc:
            logger.warning("Live price stream interrupted, retrying: %s: %s", type(exc).__name__, exc)
            await asyncio.sleep(RETRY_SECONDS)
