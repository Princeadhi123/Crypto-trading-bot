"""Paper execution against a temporary database."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from engine.trading_engine import STRATEGY_REGISTRY, TradingEngine
from models.database import AsyncSessionLocal, BotSettings, TradeRecord, init_database

BTC, ETH = "BTC/USDT", "ETH/USDT"


async def _engine() -> TradingEngine:
    await init_database()
    async with AsyncSessionLocal() as session:
        for row in (await session.execute(select(TradeRecord))).scalars():
            await session.delete(row)
        if await session.get(BotSettings, 1) is None:
            session.add(BotSettings(id=1))
        await session.commit()
    engine = TradingEngine()
    engine.risk_manager.max_drawdown_percent = 50
    engine.market_prices = {BTC: 100.0, ETH: 10.0}
    return engine


async def _rows(status):
    async with AsyncSessionLocal() as session:
        return list((await session.execute(select(TradeRecord).where(TradeRecord.status == status))).scalars())


def test_buy_add_trim_and_exit():
    async def scenario():
        engine = await _engine()
        await engine._rebalance_to({BTC: 0.5, ETH: 0.3}, "Donchian Ensemble", 0.2)
        assert engine.active_positions[BTC].quantity == pytest.approx(50)
        assert engine.paper_balance == pytest.approx(2000)
        assert engine._compute_portfolio_value() == pytest.approx(10_000)

        await engine._rebalance_to({BTC: 0.52, ETH: 0.3}, "Donchian Ensemble", 0.2)      # drift: no trade
        assert engine.active_positions[BTC].quantity == pytest.approx(50)

        engine.market_prices[BTC] = engine.active_positions[BTC].current_price = 120.0
        await engine._rebalance_to({BTC: 0.2, ETH: 0.6}, "Donchian Ensemble", 0.2)
        value = engine._compute_portfolio_value()
        assert engine.active_positions[BTC].quantity * 120 == pytest.approx(0.2 * 11_000, rel=1e-6)
        assert engine.active_positions[ETH].quantity * 10 == pytest.approx(0.6 * 11_000, rel=1e-6)
        assert 11_000 - 10 < value < 11_000                                           # only fees were lost
        trims = await _rows("closed")
        assert [t.exit_reason for t in trims] == ["rebalance"] and trims[0].profit_loss > 0
        assert {t.symbol: t.quantity for t in await _rows("open")} == pytest.approx(
            {s: p.quantity for s, p in engine.active_positions.items()})

        await engine._rebalance_to({BTC: 0.0, ETH: 0.0}, "Donchian Ensemble", 0.2)
        assert not engine.active_positions and not await _rows("open")
        pnl = sum(t.profit_loss for t in await _rows("closed"))
        assert engine.paper_balance == pytest.approx(10_000 + pnl, abs=0.01)
        async with AsyncSessionLocal() as session:
            assert (await session.get(BotSettings, 1)).paper_balance == pytest.approx(engine.paper_balance)
    asyncio.run(scenario())


def test_circuit_breaker_blocks_buys_but_not_exits():
    async def scenario():
        engine = await _engine()
        await engine._rebalance_to({BTC: 0.9}, "x", 0.2)
        engine.risk_manager.max_drawdown_percent = 10
        engine.market_prices[BTC] = engine.active_positions[BTC].current_price = 80.0
        await engine._rebalance_to({BTC: 0.0, ETH: 0.9}, "x", 0.2)
        assert not engine.active_positions and engine.risk_manager.circuit_breaker_active
    asyncio.run(scenario())


class FakeMarket:
    def __init__(self, prices):
        self.prices = prices

    async def fetch_tickers(self, symbols):
        if self.prices is None:
            raise ConnectionError("offline")
        return {s: {"last": self.prices[s]} for s in symbols if s in self.prices}


async def _cycle_with_targets(engine, targets):
    """One pass of the daily cycle with finished target weights."""
    members = {"donchian": STRATEGY_REGISTRY["donchian"]}
    candle = (datetime.now(timezone.utc) - timedelta(days=1)).date()
    engine.portfolio_plan = {"key": (candle, ("donchian",))}
    engine._portfolio_task = asyncio.create_task(asyncio.sleep(0, targets))
    await asyncio.sleep(0.01)
    await engine._run_portfolio_cycle(members)


def test_trades_use_the_live_price_not_an_old_one(monkeypatch):
    async def scenario():
        engine = await _engine()                                                    # old prices: BTC 100, ETH 10
        market = FakeMarket(None)
        monkeypatch.setattr(engine, "_get_data_exchange", lambda: market)
        await _cycle_with_targets(engine, {BTC: 0.5, ETH: 0.3})
        assert not engine.active_positions and engine._portfolio_key is None        # no prices: wait, then retry

        market.prices = {BTC: 80.0}                                                 # ETH has no price: skip it
        await _cycle_with_targets(engine, {BTC: 0.5, ETH: 0.3})
        assert set(engine.active_positions) == {BTC} and engine._portfolio_key is not None
        assert engine.active_positions[BTC].entry_price == 80.0
        assert [t.entry_price for t in await _rows("open")] == [80.0]
        assert engine._compute_portfolio_value() == pytest.approx(10_000)
    asyncio.run(scenario())


def test_partial_download_does_not_trade(monkeypatch):
    async def scenario():
        engine = await _engine()

        async def nothing(symbol, timeframe):
            return None
        monkeypatch.setattr(engine, "_fetch_ohlcv", nothing)
        assert await engine._compute_targets({}, None) is None
    asyncio.run(scenario())
