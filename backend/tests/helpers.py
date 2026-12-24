"""A temporary account and a made-up exchange for the tests."""
import asyncio
import time

import ccxt
from sqlalchemy import delete, select

from engine.trading_engine import TradingEngine
from models.database import (AsyncSessionLocal, BotSettings, PausedStrategy, RiskState, TradeRecord, get_settings,
                             init_database)

BTC, ETH, SOL, TRX = "BTC/USDT", "ETH/USDT", "SOL/USDT", "TRX/USDT"
DAY = 86_400
FEE = 0.001                             # of every purchase and sale
WORSE = 1.0005                          # paper purchases pay this much more than the price shown
_SOLD = 0.9995 / WORSE                  # and sales get 0.05% less
LOSS = 1 - _SOLD + FEE * (1 + _SOLD)    # of $1 that is invested and sold again at an unchanged price


async def new_account(**settings) -> None:
    """Empties the test database and saves these settings."""
    await init_database()
    async with AsyncSessionLocal() as session:
        for table in (TradeRecord, RiskState, PausedStrategy, BotSettings):
            await session.execute(delete(table))
        session.add(BotSettings(id=1, **settings))
        await session.commit()


async def load_engine(prices=None) -> TradingEngine:
    """An engine with the saved account, as after a restart of the server."""
    engine = TradingEngine()
    engine.market_prices = dict(prices or {BTC: 100.0, ETH: 10.0})
    engine._public_exchange = Market(prices=engine.market_prices)
    await engine._load_account()
    return engine


async def new_engine(prices=None, **settings) -> TradingEngine:
    await new_account(**settings)
    return await load_engine(prices)


async def holding(symbols, label="test", share=0.1, **settings) -> TradingEngine:
    """An engine that holds each of these coins, bought at $100."""
    engine = await new_engine(dict.fromkeys(symbols, 100.0), **settings)
    assert await engine._rebalance_to(dict.fromkeys(symbols, share), label)
    assert set(engine.active_positions) == set(symbols)
    return engine


async def rows(status: str) -> list[TradeRecord]:
    async with AsyncSessionLocal() as session:
        return list(await session.scalars(select(TradeRecord).where(TradeRecord.status == status).order_by(TradeRecord.id)))


async def reasons() -> dict[str, str]:
    """{coin: why it was sold}"""
    return {trade.symbol: trade.exit_reason for trade in await rows("closed")}


async def saved() -> BotSettings:
    async with AsyncSessionLocal() as session:
        return await get_settings(session)


async def run_round(engine: TradingEngine) -> None:
    """One daily round, from the download to the last trade."""
    engine._round_retry_at = 0.0
    await engine._run_daily_round()
    if engine._round_task:
        await asyncio.wait({engine._round_task[1]})
        await engine._run_daily_round()


class Market:
    """A coin costs $100, or what `prices` says. All fell for a year, so the strategies want none of them,
    except the `rising` ones. `failing` coins cannot be downloaded, and `unknown` ones were removed."""

    def __init__(self, rising=(), failing=(), unknown=(), prices=None, days=400):
        self.rising, self.failing, self.unknown, self.days = set(rising), set(failing), set(unknown), days
        self.requests, self.online, self.markets, self.prices = [], True, {}, prices or {}

    async def load_markets(self, reload=False):
        return self.markets

    async def fetch_ohlcv(self, symbol, timeframe, limit):
        self.requests.append(symbol)
        if symbol in self.failing or not self.online:
            raise ccxt.NetworkError("binance -1001")
        if symbol in self.unknown:
            raise ccxt.BadSymbol(symbol)
        today = int(time.time() // DAY * DAY)
        step = -0.1 if symbol in self.rising else 1.0
        return [[(today - back * DAY) * 1000, *[100.0 + back * step] * 4, 1e6] for back in range(self.days, -1, -1)]

    async def fetch_tickers(self, symbols):
        if not self.online:
            raise ccxt.NetworkError("offline")
        if self.unknown & set(symbols):
            self.markets = dict.fromkeys(set(symbols) - self.unknown)
            raise ccxt.BadSymbol("one of them")
        return {s: {"last": self.prices.get(s, 100.0)} for s in symbols}

    async def close(self):
        pass


def use(engine: TradingEngine, **market) -> Market:
    engine._public_exchange = Market(**market)
    return engine._public_exchange


def finishing_job(sender, config):
    """In place of a real backtest process: reports a result."""
    sender.send({"status": "running", "progress": 0.5})
    sender.send({"status": "completed", "progress": 1.0, "result": {"days": config.days}})


def endless_job(sender, config):
    sender.send({"status": "running"})
    time.sleep(300)
