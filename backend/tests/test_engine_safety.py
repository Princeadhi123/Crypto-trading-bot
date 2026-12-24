"""Things that must hold when something goes wrong: failed saves, crashes, restarts, and buttons pressed at a bad moment."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from engine import trading_engine as engine_module
from engine.trading_engine import StartRefused, TradingEngine
from tests.helpers import BTC, ETH, LOSS, SOL, WORSE, holding, load_engine, new_account, new_engine, reasons, rows, run_round, saved, use


def _idle_round(engine, monkeypatch):
    """The loop runs, but no strategy trades."""
    monkeypatch.setattr(engine, "_run_daily_round", lambda: asyncio.sleep(0))


class Database:
    """Stands in for the real one; while it is locked, every access fails."""

    def __init__(self, monkeypatch):
        self.locked, real = False, engine_module.AsyncSessionLocal

        def session():
            if self.locked:
                raise RuntimeError("database is locked")
            return real()
        monkeypatch.setattr(engine_module, "AsyncSessionLocal", session)


# ── Saving ──────────────────────────────────────────────────────────────

def test_cash_and_trades_are_saved_together(monkeypatch):
    async def scenario():
        engine = await holding([BTC])
        assert (await saved()).paper_balance == pytest.approx(9_000)
        engine.market_prices[ETH] = 10.0
        await engine._buy(ETH, 500.0, "x")                                              # and then the power fails
        assert (await saved()).paper_balance == pytest.approx(8_500) and len(await rows("open")) == 2

        monkeypatch.setattr(engine_module, "SAVE_RETRY_SECONDS", 0.05)
        database = Database(monkeypatch)
        database.locked = True
        await engine.sell_by_hand([BTC])
        await engine._buy(ETH, 100.0, "x")
        assert (await saved()).paper_balance == pytest.approx(8_500) and len(await rows("open")) == 2     # both old: nothing is lost
        assert "could not be saved" in engine.overview()["problem"]
        assert await engine._rebalance_to({ETH: 0.5}, "x") is False                     # no further trades until then
        with pytest.raises(RuntimeError):
            await engine.start()
        assert not engine.is_running

        version, database.locked = engine.trades_version, False
        await asyncio.sleep(0.2)                                                        # it tries again by itself
        assert not engine._unsaved and engine.overview()["problem"] is None and engine.trades_version > version
        assert (await saved()).paper_balance == pytest.approx(engine.paper_balance)
        assert [(t.symbol, t.quantity) for t in await rows("open")] == [(ETH, pytest.approx(60 / WORSE))]
        assert await reasons() == {BTC: "manual_close"}
    asyncio.run(scenario())


def test_an_account_that_was_not_read_can_never_be_overwritten(monkeypatch):
    async def scenario():
        await holding([BTC])
        engine = TradingEngine()
        with pytest.raises(RuntimeError):
            await engine._save()
        database = Database(monkeypatch)
        database.locked = True
        with pytest.raises(RuntimeError):
            await engine.start()
        assert not engine.is_running and not engine.account_loaded and engine._main_loop_task is None
        database.locked = False
        assert len(await rows("open")) == 1 and (await saved()).paper_balance == pytest.approx(9_000)
    asyncio.run(scenario())


# ── Restart, start and stop ─────────────────────────────────────────────

def test_a_restart_keeps_the_positions_and_the_stop_button_sells_them(monkeypatch):
    async def scenario():
        engine = await new_engine()
        _idle_round(engine, monkeypatch)
        assert sorted(str(r) for r in await asyncio.gather(engine.start(), engine.start(), return_exceptions=True)) \
            == ["The bot is already running", "True"]
        await engine._rebalance_to({BTC: 0.5, ETH: 0.3}, "x")
        await engine.stop(close_positions=False)
        assert len(await rows("open")) == 2 and (await saved()).is_running

        back = await load_engine()
        _idle_round(back, monkeypatch)
        assert await back.start(after_restart=True) is True
        assert set(back.active_positions) == {BTC, ETH} and back.portfolio_value() == pytest.approx(2_000 + 8_000 / WORSE)
        assert await back.start(after_restart=True) is False                            # it runs already
        assert await back.stop() == [] and not await rows("open")
        assert set((await reasons()).values()) == {"bot_stopped"} and not (await saved()).is_running
        assert await back.start(after_restart=True) is False                            # stopped by the user: stay stopped
        assert back.overview()["realized_pnl"] == pytest.approx(-8_000 * LOSS)
    asyncio.run(scenario())


def test_real_trading_is_never_resumed_or_started_by_itself(monkeypatch):
    async def scenario():
        await new_account(paper_trading_enabled=False, is_running=True)
        engine = await load_engine()
        assert await engine.start(after_restart=True) is False and not engine.is_running
        for value, reason in (("true", "locked"), ("false", "API_KEY")):
            monkeypatch.setenv("PAPER_TRADING", value)
            with pytest.raises(StartRefused, match=reason):
                await engine.start()
    asyncio.run(scenario())


def test_start_while_stopping_waits_and_keeps_the_account(monkeypatch):
    """Pressing Start before Stop had finished once reset the cash and lost the sales."""
    async def scenario():
        engine = await holding([BTC, ETH, SOL])
        _idle_round(engine, monkeypatch)
        await engine.start()
        real_sell = engine._sell

        async def slow_sell(*args, **kwargs):
            await asyncio.sleep(0.05)
            return await real_sell(*args, **kwargs)
        monkeypatch.setattr(engine, "_sell", slow_sell)
        stopping = asyncio.create_task(engine.stop())
        await asyncio.sleep(0.06)
        assert await engine.start() is True and stopping.done()
        assert not engine.active_positions and engine.portfolio_value() == pytest.approx(10_000 - 3_000 * LOSS)
        assert (await saved()).paper_balance == pytest.approx(engine.paper_balance)
        await engine.stop()
    asyncio.run(scenario())


def test_stop_waits_for_a_trade_in_progress(monkeypatch):
    async def scenario():
        engine = await new_engine()
        started = asyncio.Event()

        async def slow_fill(symbol, side, quantity, price):
            started.set()
            await asyncio.sleep(0.2)
            return quantity, price
        monkeypatch.setattr(engine, "_fill", slow_fill)
        monkeypatch.setattr(engine, "_run_daily_round", lambda: engine._rebalance_to({BTC: 0.1, ETH: 0.1}, "x"))
        await engine.start()
        await started.wait()
        await engine.stop(close_positions=False)
        assert [t.symbol for t in await rows("open")] == [BTC]                          # finished, but no second purchase
        assert (await saved()).paper_balance == pytest.approx(9_000)
    asyncio.run(scenario())


def test_stop_names_the_coins_it_could_not_sell():
    """Without a known price it must not invent one: the coin stays in the account."""
    async def scenario():
        engine = await holding([BTC, ETH])
        engine._public_exchange.online = False
        del engine.market_prices[ETH]
        assert await engine.stop() == [ETH]
        assert set(engine.active_positions) == {ETH} and await reasons() == {BTC: "bot_stopped"}
        engine._public_exchange.online = True
        assert await engine.sell_by_hand([ETH, "NONE/USDT"]) == [] and not engine.active_positions
    asyncio.run(scenario())


# ── Limits ──────────────────────────────────────────────────────────────

def test_the_emergency_stop_works_while_the_daily_round_fails(monkeypatch):
    async def scenario():
        engine = await holding([BTC, SOL])

        async def broken():
            raise RuntimeError("anything")
        monkeypatch.setattr(engine, "_run_daily_round", broken)
        await engine.start()
        await asyncio.sleep(0.1)
        engine.market_prices[SOL] = 74.9
        await asyncio.sleep(0.2)
        assert set(engine.active_positions) == {BTC} and await reasons() == {SOL: "stop_loss"}
        await engine.stop(close_positions=False)
    asyncio.run(scenario())


def test_a_coin_sold_by_hand_or_by_the_stop_is_not_bought_back_the_same_day():
    async def scenario():
        engine = await holding([BTC, ETH, SOL])
        await engine.sell_by_hand([BTC])
        engine.market_prices[SOL] = 70.0
        await engine._check_emergency_stop()
        wanted = {BTC: 0.1, ETH: 0.1, SOL: 0.1}
        await engine._rebalance_to(wanted, "test")
        assert set(engine.active_positions) == {ETH}

        back = await load_engine(dict.fromkeys(wanted, 100.0))                          # also after a restart
        await back._rebalance_to(wanted, "test")
        assert set(back.active_positions) == {ETH}
        back._no_rebuy = {s: day - timedelta(days=1) for s, day in back._no_rebuy.items()}      # the next day
        await back._rebalance_to(wanted, "test")
        assert set(back.active_positions) == set(wanted)
    asyncio.run(scenario())


def test_the_drawdown_limit_survives_a_restart_and_buys_right_after_a_reset():
    async def scenario():
        engine = await holding([BTC], active_strategies="btc_trend")
        engine.risk_manager.peak_portfolio_value = 30_000.0
        await engine._rebalance_to({BTC: 0.1, ETH: 0.5}, "test")                        # 67% down: no buying
        assert engine.risk_manager.circuit_breaker_active and set(engine.active_positions) == {BTC}

        back = await load_engine()
        use(back, rising={BTC, ETH})
        overview = back.overview()
        assert overview["circuit_breaker_active"] and overview["current_drawdown"] == pytest.approx(66.7, abs=0.1)
        await run_round(back)
        assert set(back.active_positions) == {BTC}
        await back.reset_drawdown()
        assert back.overview()["current_drawdown"] == 0 and not back.overview()["circuit_breaker_active"]
        await run_round(back)                                                           # not only the next day
        assert set(back.active_positions) == {BTC, ETH}
        assert not (await load_engine()).risk_manager.circuit_breaker_active
    asyncio.run(scenario())


# ── Settings ────────────────────────────────────────────────────────────

async def _save_settings(**values):
    async with engine_module.AsyncSessionLocal() as session:
        row = await engine_module.get_settings(session)
        for name, value in values.items():
            setattr(row, name, value)
        await session.commit()


def test_new_settings_are_used_at_once_but_the_mode_waits_for_the_next_start(monkeypatch):
    async def scenario():
        engine = await holding([BTC], active_strategies="btc_trend")
        _idle_round(engine, monkeypatch)
        await engine.start()
        await _save_settings(active_strategies="donchian,removed_long_ago,encoder", max_drawdown_percent=20)
        assert await engine.settings_changed() is True
        assert engine.active_strategy_names == ["donchian", "encoder"] and engine.risk_manager.max_drawdown_percent == 20

        await _save_settings(paper_trading_enabled=False)
        assert await engine.settings_changed() is False
        assert engine.paper_trading and set(engine.active_positions) == {BTC}           # virtual coins never cause real orders
        await engine.stop(close_positions=False)
        assert await engine.settings_changed() is True
        assert not engine.paper_trading and not engine.active_positions
        await _save_settings(paper_trading_enabled=True)
        await engine.settings_changed()
        assert set(engine.active_positions) == {BTC}
    asyncio.run(scenario())


def test_a_new_paper_balance_starts_the_drawdown_from_there():
    async def scenario():
        engine = await holding([BTC])
        await engine.set_paper_balance(500.0)
        assert engine.overview()["current_drawdown"] == 0 and engine.portfolio_value() == pytest.approx(500 + 1_000 / WORSE)
        assert (await saved()).paper_balance == 500.0
    asyncio.run(scenario())


def test_overview_has_everything_the_dashboard_shows():
    async def scenario():
        engine = await holding([BTC, ETH], active_strategies="btc_trend")
        engine.market_prices[BTC] = 110.0
        overview = engine.overview()
        position = next(p for p in overview["positions"] if p["symbol"] == BTC)
        assert position["unrealized_pnl"] == pytest.approx(1_100 / WORSE - 1_000, abs=0.001) \
            and position["unrealized_pnl_percent"] == pytest.approx(110 / WORSE - 100, abs=0.01)
        assert position["stop_loss_price"] == pytest.approx(75 * WORSE) and position["current_price"] == 110.0
        assert datetime.fromisoformat(position["opened_at"]).tzinfo is not None
        assert overview["total_equity"] == pytest.approx(8_000 + 2_100 / WORSE) and overview["available_balance"] == pytest.approx(8_000)
        assert list(overview["prices"]) == [BTC, ETH] and overview["paper_trading"] and not overview["is_running"]
        assert datetime.now(timezone.utc) - datetime.fromisoformat(position["opened_at"]) < timedelta(minutes=1)
    asyncio.run(scenario())
