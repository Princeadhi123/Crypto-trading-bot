"""Trading with virtual and real money, and the daily round, against a temporary database."""
import asyncio
from datetime import datetime, timedelta, timezone

import ccxt
import pandas as pd
import pytest

import engine.portfolio_execution as execution
from engine import trading_engine as engine_module
from engine.candles import LIVE_SYMBOLS
from engine.portfolio_backtester import simulate
from engine.strategies.registry import STRATEGY_REGISTRY
from engine.trading_engine import ActivePosition
from tests.helpers import BTC, ETH, FEE, LOSS, SOL, TRX, WORSE, holding, load_engine, new_engine, reasons, rows, run_round, saved, use

ALL_FIVE = " + ".join(s.name for s in STRATEGY_REGISTRY.values())
TREND = STRATEGY_REGISTRY["btc_trend"].name


def test_buy_add_trim_and_exit():
    async def scenario():
        engine = await new_engine()
        assert await engine._rebalance_to({BTC: 0.5, ETH: 0.3}, "x")
        bought = engine.active_positions[BTC].quantity
        assert bought == pytest.approx(50 / WORSE)
        assert engine.paper_balance == pytest.approx(2000)
        assert engine.portfolio_value() == pytest.approx(2_000 + 8_000 / WORSE)

        await engine._rebalance_to({BTC: 0.52, ETH: 0.3}, "x")                        # a small drift: no trade
        assert engine.active_positions[BTC].quantity == bought

        engine.market_prices[BTC] = 120.0
        value, eth = engine.portfolio_value(), engine.active_positions[ETH].quantity
        await engine._rebalance_to({BTC: 0.2, ETH: 0.6}, "x")
        assert engine.active_positions[BTC].quantity * 120 == pytest.approx(0.2 * value, rel=1e-6)
        assert engine.active_positions[ETH].quantity == pytest.approx(eth + (0.06 * value - eth) / WORSE, rel=1e-6)
        assert value - 15 < engine.portfolio_value() < value - 5                      # only the costs were lost
        trims = await rows("closed")
        assert [t.exit_reason for t in trims] == ["rebalance"] and trims[0].profit_loss > 0
        assert {t.symbol: t.quantity for t in await rows("open")} == pytest.approx(
            {s: p.quantity for s, p in engine.active_positions.items()})

        await engine._rebalance_to({BTC: 0.0, ETH: 0.0}, "x")
        assert not engine.active_positions and not await rows("open")
        results = sum(t.profit_loss for t in await rows("closed"))
        assert engine.paper_balance == pytest.approx(10_000 + results, abs=0.01)
        assert engine.total_realized_pnl == pytest.approx(results, abs=0.01)
        assert (await saved()).paper_balance == pytest.approx(engine.paper_balance)
    asyncio.run(scenario())


def test_added_purchases_average_the_entry_price_and_move_the_stop():
    async def scenario():
        engine = await new_engine()
        await engine._buy(BTC, 1_000, "x")
        engine.market_prices[BTC] = 200.0
        await engine._buy(BTC, 1_000, "x")
        position = engine.active_positions[BTC]
        coins, stop = pytest.approx(15 / WORSE), pytest.approx(100 * WORSE)
        assert position.quantity == coins and position.entry_price == pytest.approx(2_000 / 15 * WORSE)
        assert position.stop_loss == stop
        assert [(t.quantity, t.stop_loss_price) for t in await rows("open")] == [(coins, stop)]
    asyncio.run(scenario())


def test_paper_trades_cost_as_much_as_in_a_backtest():
    """The fee, and a price 0.05% worse than the one shown."""
    async def scenario():
        engine = await new_engine()
        await engine._buy(BTC, 1_000, "x")
        assert engine.paper_balance == pytest.approx(9_000) and engine.active_positions[BTC].entry_price == pytest.approx(100.05)
        engine.market_prices[BTC] = 120.0
        await engine._sell(BTC, "rebalance", 6.0)                                     # leaves far more than the smallest order
        await engine._sell(BTC, "signal_exit")
        assert [t.exit_price for t in await rows("closed")] == [pytest.approx(119.94)] * 2 and not await rows("open")

        days = pd.date_range("2024-01-01", periods=3)
        close = pd.DataFrame({BTC: [100.0, 120.0, 120.0]}, days)
        market = {"close": close, "low": close, "quote_volume": close * 1e6}
        run = simulate(pd.DataFrame({BTC: [0.1, 0.0, 0.0]}, days), market, None)
        assert engine.paper_balance == pytest.approx(run.equity.iloc[-1], abs=0.001)
    asyncio.run(scenario())


def test_purchases_never_spend_more_than_the_cash():
    async def scenario():
        engine = await new_engine()
        await engine._rebalance_to({BTC: 0.7, ETH: 0.7}, "x")
        assert engine.active_positions[BTC].quantity == pytest.approx(70 / WORSE) and 0 < engine.paper_balance < 10     # enough for the fees
        assert await engine._sell_coins([BTC, ETH], "manual_close") == [] and engine.paper_balance == pytest.approx(10_000 * (1 - LOSS), abs=0.1)
    asyncio.run(scenario())


def test_the_drawdown_limit_stops_purchases_but_not_sales():
    async def scenario():
        engine = await new_engine(max_drawdown_percent=10)
        await engine._rebalance_to({BTC: 0.9}, "x")
        engine.market_prices[BTC] = 80.0
        await engine._rebalance_to({BTC: 0.0, ETH: 0.9}, "x")
        assert not engine.active_positions and engine.risk_manager.circuit_breaker_active
        await engine._rebalance_to({ETH: 0.9}, "x")
        assert not engine.active_positions
        await engine.reset_drawdown()
        await engine._rebalance_to({ETH: 0.9}, "x")
        assert set(engine.active_positions) == {ETH}
    asyncio.run(scenario())


# ── The daily round ─────────────────────────────────────────────────────

def test_the_round_buys_what_the_strategies_want_once_a_day():
    async def scenario():
        engine = await new_engine(active_strategies="btc_trend")
        market = use(engine, rising={BTC})
        engine.market_prices.clear()
        await run_round(engine)
        assert {s: p.quantity for s, p in engine.active_positions.items()} == pytest.approx({BTC: 47.5 / WORSE})
        assert engine.portfolio_plan["targets"] == {BTC: 0.475} and engine.round_problem is None
        market.rising = set()
        requests = len(market.requests)
        await run_round(engine)
        assert set(engine.active_positions) == {BTC} and len(market.requests) == requests             # not again today
    asyncio.run(scenario())


def test_switching_strategies_changes_the_coins_at_once_also_when_switching_back():
    async def scenario():
        engine = await holding([BTC, ETH, SOL, TRX], label=ALL_FIVE, active_strategies="btc_trend")
        use(engine, rising={ETH})
        await run_round(engine)
        assert set(engine.active_positions) == {ETH} and engine.active_positions[ETH].strategy == TREND
        assert await reasons() == dict.fromkeys((BTC, SOL, TRX), "strategy_change")
        assert engine.active_positions[ETH].quantity * 100 == pytest.approx(4_750, rel=0.01)

        engine.active_strategy_names = ["btc_trend", "trend_mix"]
        await run_round(engine)
        combined = engine.active_positions[ETH].strategy
        engine.active_strategy_names = ["btc_trend"]                                 # back again on the same day
        await run_round(engine)
        assert combined != TREND == engine.active_positions[ETH].strategy
    asyncio.run(scenario())


def test_the_round_sells_a_coin_whose_trend_has_ended():
    async def scenario():
        engine = await holding([BTC, ETH], label=TREND, active_strategies="btc_trend")
        use(engine, rising={ETH})
        await run_round(engine)
        assert await reasons() == {BTC: "signal_exit"}
    asyncio.run(scenario())


def test_when_every_strategy_is_paused_everything_is_sold(monkeypatch):
    async def scenario():
        engine = await holding([BTC, ETH], active_strategies="btc_trend")
        use(engine, rising={BTC, ETH})
        monkeypatch.setattr(STRATEGY_REGISTRY["btc_trend"], "enabled", False)
        await run_round(engine)
        assert not engine.active_positions and set((await reasons()).values()) == {"strategy_change"}
        monkeypatch.setattr(STRATEGY_REGISTRY["btc_trend"], "enabled", True)
        await run_round(engine)                                                      # it buys again right after the pause
        assert set(engine.active_positions) == {BTC, ETH}
    asyncio.run(scenario())


def test_without_an_answer_from_the_exchange_nothing_is_traded_and_it_tries_again():
    async def scenario():
        engine = await new_engine(active_strategies="btc_trend")
        market = use(engine, rising={BTC, ETH})
        await engine._run_daily_round()
        await asyncio.wait({engine._round_task[1]})
        market.online = False                                                        # just before trading
        await engine._run_daily_round()
        assert not engine.active_positions and "does not answer" in engine.round_problem
        market.online = True
        await engine._run_daily_round()
        assert engine._round_task is None                                            # not at once, but a minute later
        await run_round(engine)
        assert set(engine.active_positions) == {BTC, ETH} and engine.round_problem is None
    asyncio.run(scenario())


def test_trades_use_the_live_price_not_an_old_one():
    async def scenario():
        engine = await new_engine({BTC: 500.0, ETH: 1.0}, active_strategies="btc_trend")
        market = use(engine, rising={BTC, ETH})

        async def tickers(symbols):
            return {BTC: {"last": 80.0}}                                             # no price for ETH: do not buy it
        market.fetch_tickers = tickers
        await run_round(engine)
        assert {t.symbol: t.entry_price for t in await rows("open")} == {BTC: pytest.approx(80 * WORSE)}
        assert engine.portfolio_value() == pytest.approx(5_250 + 4_750 / WORSE)
    asyncio.run(scenario())


def test_a_coin_the_exchange_removed_is_sold_and_does_not_hold_up_the_others():
    async def scenario():
        engine = await holding([BTC, "NEAR/USDT"], active_strategies="donchian")
        use(engine, unknown={"NEAR/USDT"})
        await run_round(engine)
        assert not engine.active_positions and len(await rows("closed")) == 2        # NEAR at its last known price
        assert engine.round_problem is None
    asyncio.run(scenario())


def test_the_round_waits_for_missing_coins_but_not_forever(monkeypatch):
    async def scenario():
        engine = await new_engine(active_strategies="donchian")
        monkeypatch.setattr(execution, "DOWNLOAD_ATTEMPTS", 2)
        monkeypatch.setattr(execution.asyncio, "sleep", lambda _s, real=asyncio.sleep: real(0))
        market = use(engine, failing={"NEAR/USDT"})
        members = engine._active_strategies()
        candle = (datetime.now(timezone.utc) - timedelta(days=1)).date()
        assert await engine._compute_targets(members, candle) is None
        assert "NEAR" in engine.round_problem and "BTC" not in engine.round_problem
        assert market.requests.count("NEAR/USDT") == 2 and market.requests.count(BTC) == 1     # only the failed one again

        engine._incomplete_since = (candle, engine._incomplete_since[1] - execution.MAX_WAIT_SECONDS)
        assert len(await engine._compute_targets(members, candle)) == len(LIVE_SYMBOLS) - 1    # it never came back

        market.failing = set(LIVE_SYMBOLS[1:11])                                               # too many: never trade
        engine._candles = (None, {})
        engine._incomplete_since = (candle, -1e9)
        assert await engine._compute_targets(members, candle) is None
    asyncio.run(scenario())


@pytest.mark.parametrize("strategy, missing", [("btc_trend", ETH), ("trend_mix", BTC), ("donchian", BTC)])
def test_the_round_never_goes_on_without_bitcoin_or_one_of_a_pair(strategy, missing, monkeypatch):
    """Without Ethereum's prices, its half of the money must not go into Bitcoin."""
    async def scenario():
        engine = await new_engine(active_strategies=strategy)
        monkeypatch.setattr(execution, "DOWNLOAD_ATTEMPTS", 1)
        monkeypatch.setattr(execution, "MAX_WAIT_SECONDS", -1)
        use(engine, rising={BTC, ETH}, failing={missing})
        await run_round(engine)
        assert not engine.active_positions and missing.split("/")[0] in engine.round_problem
    asyncio.run(scenario())


def test_only_closed_days_reach_the_strategies():
    async def scenario():
        engine = await new_engine()
        use(engine, unknown={ETH})
        candle = (datetime.now(timezone.utc) - timedelta(days=1)).date()
        frame = await engine._fetch_days(BTC, candle)
        assert frame["timestamp"].iloc[-1].date() == candle and len(frame) == 400
        assert (await engine._fetch_days(ETH, candle)).empty
    asyncio.run(scenario())


def test_the_round_starts_after_the_midnight_rush(monkeypatch):
    async def scenario():
        engine = await new_engine(active_strategies="donchian")

        class Clock(datetime):
            second_now = 5

            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 25, 0, 0, cls.second_now, tzinfo=tz)
        monkeypatch.setattr(execution, "datetime", Clock)
        monkeypatch.setattr(engine, "_compute_targets", lambda *_: asyncio.sleep(0))
        await engine._run_daily_round()
        assert engine._round_task is None
        Clock.second_now = execution.SETTLE_SECONDS
        await engine._run_daily_round()
        assert engine._round_task is not None
        await engine._round_task[1]
    asyncio.run(scenario())


# ── Real orders ─────────────────────────────────────────────────────────

class RealExchange:
    """Fills orders at $100 after a short wait. `answers` replaces that: an error to raise, or the filled amount."""

    def __init__(self, *answers):
        self.answers, self.orders, self.known = list(answers), [], {}
        self.balance = 1_000.0

    async def load_markets(self):
        pass

    def amount_to_precision(self, symbol, amount):
        return str(int(amount * 1000) / 1000)                                         # rounds down, like Binance

    async def create_order(self, symbol, kind, side, amount, price, params):
        assert kind == "market" and price is None
        self.orders.append((symbol, side, amount))
        await asyncio.sleep(0.01)
        answer = self.answers.pop(0) if self.answers else amount
        if isinstance(answer, Exception):
            raise answer
        return {"average": 100.0, "filled": answer}

    async def fetch_order(self, order_id, symbol, params):
        if params["clientOrderId"] not in self.known and None not in self.known:
            raise ccxt.OrderNotFound("no such order")
        return self.known[None]

    async def fetch_balance(self):
        return {"USDT": {"free": self.balance}}


async def _real(exchange, quantity=0.0):
    """An engine that trades real money, holding this much Bitcoin."""
    engine = await new_engine(paper_trading_enabled=False)
    engine.exchange, engine.real_cash = exchange, 1_000.0
    if quantity:
        position = engine.active_positions[BTC] = ActivePosition(BTC, "x", 100.0, quantity)
        await engine._save(position)
    return engine


def test_a_real_sale_is_sent_once_and_ignores_rounding_dust():
    async def scenario():
        exchange = RealExchange()
        engine = await _real(exchange, 0.99990)
        assert sorted(await asyncio.gather(*[engine._sell(BTC, "stop_loss") for _ in range(3)])) == [False, False, True]
        assert exchange.orders == [(BTC, "sell", 0.999)] and not engine.active_positions and not await rows("open")
    asyncio.run(scenario())


def test_a_real_sale_that_was_not_filled_keeps_the_position():
    async def scenario():
        engine = await _real(RealExchange(0.0, ccxt.InsufficientFunds("no"), 0.4), 1.0)
        for _ in range(2):
            assert await engine._sell(BTC, "stop_loss") is False
            assert engine.active_positions[BTC].quantity == 1.0 and not engine._closing      # the next check may try again
        assert await engine._sell(BTC, "stop_loss")                                          # only a part was filled
        assert engine.active_positions[BTC].quantity == pytest.approx(0.6)
        assert [t.quantity for t in await rows("closed")] == [0.4] and [t.quantity for t in await rows("open")] == [0.6]
    asyncio.run(scenario())


def test_a_real_order_without_an_answer_is_looked_up_and_never_sent_twice(monkeypatch):
    monkeypatch.setattr(engine_module.asyncio, "sleep", lambda _s, real=asyncio.sleep: real(0))

    async def scenario():
        exchange = RealExchange(ccxt.RequestTimeout("lost"), ccxt.RequestTimeout("lost"))
        engine = await _real(exchange)
        engine.market_prices[BTC] = 100.0
        assert await engine._buy(BTC, 200.0, "x") is False and not engine.active_positions    # the exchange never got it
        exchange.known = {None: {"average": 100.0, "filled": 2.0}}
        assert await engine._buy(BTC, 200.0, "x")
        assert engine.active_positions[BTC].quantity == pytest.approx(2.0 * (1 - FEE))        # the fee is taken in coins
        assert len(exchange.orders) == 2 and engine.real_cash == pytest.approx(800)
    asyncio.run(scenario())


def test_real_and_virtual_trades_never_mix():
    async def scenario():
        engine = await holding([BTC])
        assert engine.real_trading_problem()                                                  # locked by default
        engine = await _real(RealExchange(), 1.0)
        assert engine.available_cash() == 1_000.0 and engine.portfolio_value() == pytest.approx(1_100)
        paper_cash = (await saved()).paper_balance
        await engine._sell(BTC, "manual_close")
        assert (await saved()).paper_balance == paper_cash                                    # untouched
        assert [t.is_paper_trade for t in await rows("closed")] == [False]
        assert (await load_engine()).paper_trading is False
    asyncio.run(scenario())
