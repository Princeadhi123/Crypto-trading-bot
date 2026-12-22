import asyncio
import json

import pytest
import websockets

from engine import price_feed


class FakeExchange:
    def __init__(self):
        self.calls = 0

    async def fetch_tickers(self, symbols):
        self.calls += 1
        return {s: {"last": 100.0 + self.calls} for s in symbols}


def test_dashboard_coins_come_first_and_are_still_traded():
    symbols = price_feed.wanted_symbols({"AAVE/USDT", "BTC/USDT"})
    assert symbols[:2] == ["BTC/USDT", "ETH/USDT"] and symbols[-1] == "AAVE/USDT"
    assert len(symbols) == len(set(symbols)) and "MATIC/USDT" not in symbols


async def _run_against(handler, monkeypatch, seconds, extra=lambda: set()):
    exchange, prices = FakeExchange(), {}
    async with websockets.serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setattr(price_feed, "STREAM_URL", f"ws://127.0.0.1:{port}/stream?streams=")
        monkeypatch.setattr(price_feed, "RETRY_SECONDS", 0.05)
        monkeypatch.setattr(price_feed, "SILENCE_SECONDS", 0.2)
        task = asyncio.create_task(price_feed.run(exchange, prices, extra))
        await asyncio.sleep(seconds)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    return exchange, prices


def test_stream_updates_prices(monkeypatch):
    async def handler(connection):
        for price in ("200.5", "0", "201.5"):
            await connection.send(json.dumps({"data": {"s": "BTCUSDT", "c": price}}))
        await connection.send(json.dumps({"data": {"s": "UNKNOWN", "c": "1"}}))
        await asyncio.sleep(0.1)

    _, prices = asyncio.run(_run_against(handler, monkeypatch, 0.08))
    assert prices["BTC/USDT"] == 201.5 and prices["ETH/USDT"] == 101.0
    assert list(prices)[:2] == ["BTC/USDT", "ETH/USDT"] and "UNKNOWN" not in prices


def test_silent_or_broken_stream_falls_back_to_requests(monkeypatch):
    async def silent(connection):
        await asyncio.sleep(5)

    async def broken(connection):
        await connection.send("not json")

    for handler in (silent, broken):
        exchange, prices = asyncio.run(_run_against(handler, monkeypatch, 1.2))
        assert exchange.calls >= 3 and prices["BTC/USDT"] == 100.0 + exchange.calls


def test_new_coins_are_added_to_the_stream(monkeypatch):
    extra, paths = set(), []

    async def handler(connection):
        paths.append(connection.request.path)
        while True:
            await connection.send(json.dumps({"data": {"s": "BTCUSDT", "c": "5"}}))
            extra.add("LINK/USDT")
            await asyncio.sleep(0.02)

    asyncio.run(_run_against(handler, monkeypatch, 0.4, lambda: extra))
    assert "linkusdt" not in paths[0] and "linkusdt@miniTicker" in paths[1]
