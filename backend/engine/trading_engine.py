"""
The trading engine: the account (cash and open positions) and the loop that looks after it.

Once a second, the loop checks the emergency stop and runs the daily round if it is due
(engine/portfolio_execution.py). The bot only buys coins with free cash: no borrowing, and
no bets on falling prices.

Trades, cash, the drawdown limit's state and whether the bot is running are always saved
together, so a crash can never leave one without the other.
"""
import asyncio
import logging
import os
import time
import uuid
from datetime import date, datetime, timezone
from typing import Iterable, Optional

import ccxt.async_support as ccxt
from sqlalchemy import func, select, update

from engine import price_feed
from engine.portfolio_backtester import EMERGENCY_STOP_PERCENT, FEE_RATE, MIN_TRADE_USD, SLIPPAGE_BPS
from engine.portfolio_execution import PortfolioExecutionMixin
from engine.risk_manager import RiskManager
from engine.strategies.registry import STRATEGY_REGISTRY, selected_strategies
from models.database import AsyncSessionLocal, BotSettings, PausedStrategy, RiskState, TradeRecord, get_settings

logger = logging.getLogger(__name__)

LOOP_SECONDS = 1
ERROR_PAUSE_SECONDS = 5
SAVE_RETRY_SECONDS = 15            # after a failed database write
STOP_WAIT_SECONDS = 50             # let an order in progress finish before stopping (systemd waits 90)
ORDER_LOOKUPS = 5
NO_REBUY_REASONS = ("stop_loss", "manual_close")    # not bought again before the next day


class StartRefused(Exception):
    """The bot must not start now. The dashboard shows the text."""


class ActivePosition:
    """Coins the bot holds. Once they are sold, `exit` holds the price, the result and the reason."""

    def __init__(self, symbol: str, strategy: str, entry_price: float, quantity: float,
                 trade_id: int = 0, opened_at: Optional[datetime] = None):
        self.symbol = symbol
        self.strategy = strategy                    # names of the strategies that hold it, joined by " + "
        self.entry_price = entry_price              # average purchase price
        self.quantity = quantity
        self.trade_id = trade_id                    # 0: not in the database yet
        self.opened_at = opened_at or datetime.now(timezone.utc)
        self.exit: dict = {}

    @property
    def stop_loss(self) -> float:
        return self.entry_price * (1 - EMERGENCY_STOP_PERCENT / 100)

    def record(self) -> dict:
        """The position as a row of the trades table."""
        return {
            "symbol": self.symbol, "side": "BUY", "strategy": self.strategy, "entry_price": self.entry_price,
            "quantity": self.quantity, "stop_loss_price": self.stop_loss, "opened_at": self.opened_at,
            "status": "closed" if self.exit else "open", **self.exit,
        }


class TradingEngine(PortfolioExecutionMixin):
    def __init__(self):
        self.is_running = False
        self.resume_after_restart = False           # saved as `is_running`: go on trading when the server is back
        self.account_loaded = False
        self.paper_trading = True
        self.paper_balance = 10_000.0               # free virtual cash
        self.real_cash = 0.0                        # free USDT on the exchange
        self.active_positions: dict[str, ActivePosition] = {}
        self.total_realized_pnl = 0.0
        self.active_strategy_names: list[str] = []
        self.risk_manager = RiskManager()
        self.market_prices: dict[str, float] = {}   # kept current by engine/price_feed.py
        self.exchange: Optional[ccxt.Exchange] = None               # with API keys, for real orders
        self._public_exchange: Optional[ccxt.Exchange] = None       # without keys, for prices only
        self._lifecycle_lock = asyncio.Lock()       # start, stop, settings and sales by hand take turns
        self._main_loop_task: Optional[asyncio.Task] = None
        self._stopping = False
        self._closing: set[str] = set()             # coins with a sell order in progress
        self._no_rebuy: dict[str, date] = {}        # coins sold by the emergency stop or by hand, and the day
        self._unsaved: dict[ActivePosition, None] = {}              # trades not in the database yet, in order
        self._save_failed = False
        self._save_lock = asyncio.Lock()
        self._save_tasks: set[asyncio.Task] = set()
        self.trades_version = 0                     # goes up when trades are saved: the pages then load them again
        self._init_round()

    # ── Account ────────────────────────────────────────────────────────

    def available_cash(self) -> float:
        return self.paper_balance if self.paper_trading else self.real_cash

    def price_of(self, position: ActivePosition) -> float:
        return self.market_prices.get(position.symbol) or position.entry_price

    def portfolio_value(self) -> float:
        return self.available_cash() + sum(self.price_of(p) * p.quantity for p in self.active_positions.values())

    def overview(self) -> dict:
        """Everything that changes by the second. The dashboard asks for it all the time, so no database request."""
        value = self.portfolio_value()
        positions = [{
            "symbol": p.symbol,
            "strategy": p.strategy,
            "entry_price": p.entry_price,
            "current_price": self.price_of(p),
            "quantity": p.quantity,
            "unrealized_pnl": round((self.price_of(p) - p.entry_price) * p.quantity, 4),
            "unrealized_pnl_percent": round((self.price_of(p) / p.entry_price - 1) * 100, 4),
            "stop_loss_price": p.stop_loss,
            "opened_at": p.opened_at.isoformat(),
        } for p in self.active_positions.values()]
        return {
            "is_running": self.is_running,
            "paper_trading": self.paper_trading,
            "total_equity": round(value, 4),
            "available_balance": round(self.available_cash(), 4),
            "unrealized_pnl": round(sum(p["unrealized_pnl"] for p in positions), 4),
            "realized_pnl": round(self.total_realized_pnl, 4),
            "current_drawdown": round(self.risk_manager.compute_current_drawdown_percent(value), 2),
            "max_drawdown_percent": self.risk_manager.max_drawdown_percent,
            "circuit_breaker_active": self.risk_manager.circuit_breaker_active,
            "positions": positions,
            "prices": {s: self.market_prices[s] for s in price_feed.DASHBOARD_SYMBOLS if s in self.market_prices},
            "problem": "The latest trades could not be saved yet." if self._save_failed else self.round_problem,
            "trades_version": self.trades_version,
        }

    async def _load_account(self) -> None:
        """Read the account of the mode chosen in the settings (virtual or real money) from the database.
        Virtual positions must never trigger real orders, so only this mode's trades count."""
        if (self._unsaved or self._save_failed) and not await self._save():
            raise RuntimeError("Earlier trades are not saved yet")
        midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        async with AsyncSessionLocal() as session:
            settings = await get_settings(session)
            paper = settings.paper_trading_enabled
            mine = TradeRecord.is_paper_trade == paper
            realized = await session.scalar(
                select(func.sum(TradeRecord.profit_loss)).where(mine, TradeRecord.status == "closed"))
            sold_today = (await session.scalars(select(TradeRecord.symbol).where(
                mine, TradeRecord.closed_at >= midnight, TradeRecord.exit_reason.in_(NO_REBUY_REASONS)))).all()
            held = (await session.scalars(
                select(TradeRecord).where(mine, TradeRecord.status == "open").order_by(TradeRecord.id))).all()
            risk = await session.get(RiskState, paper)
            paused = set((await session.scalars(select(PausedStrategy.id))).all())
        # Only now that everything was read: an error must not leave half an account
        self.paper_trading, self.paper_balance = paper, settings.paper_balance
        self.resume_after_restart = settings.is_running
        self.total_realized_pnl = float(realized or 0.0)
        self._no_rebuy = dict.fromkeys(sold_today, midnight.date())
        self.active_positions = {row.symbol: ActivePosition(
            row.symbol, row.strategy, row.entry_price, row.quantity, trade_id=row.id,
            opened_at=row.opened_at.replace(tzinfo=timezone.utc)) for row in held}      # stored in UTC without a zone
        self.risk_manager = RiskManager(settings.max_drawdown_percent)
        if risk is not None:
            self.risk_manager.peak_portfolio_value = risk.peak_portfolio_value
            self.risk_manager.circuit_breaker_active = risk.circuit_breaker_active
        self.active_strategy_names = selected_strategies(settings.active_strategies)
        for key, strategy in STRATEGY_REGISTRY.items():
            strategy.enabled = key not in paused
        self.account_loaded = True
        await self._refresh_real_cash()

    async def _save(self, *changed: ActivePosition) -> bool:
        """Save the account and the changed trades. After an error they stay in memory and are written again
        later. False if it failed."""
        if not self.account_loaded:
            raise RuntimeError("The account has not been read yet")     # saving would replace it with an empty one
        self._unsaved.update(dict.fromkeys(changed))
        # A task of its own, so stopping the bot cannot cut it off in the middle
        return await asyncio.shield(self._in_background(self._write_account()))

    def _in_background(self, work) -> asyncio.Task:
        task = asyncio.create_task(work)
        self._save_tasks.add(task)                  # the event loop itself keeps no strong reference
        task.add_done_callback(self._save_tasks.discard)
        return task

    async def _write_account(self) -> bool:
        async with self._save_lock:
            batch, self._unsaved = self._unsaved, {}
            rows = [(position, position.record()) for position in batch]
            account = {"is_running": self.resume_after_restart}
            if self.paper_trading:
                account["paper_balance"] = round(self.paper_balance, 8)
            risk = RiskState(is_paper_trade=self.paper_trading,
                             peak_portfolio_value=self.risk_manager.peak_portfolio_value,
                             circuit_breaker_active=self.risk_manager.circuit_breaker_active)
            new: list[tuple[ActivePosition, TradeRecord]] = []
            saved = False
            try:
                async with AsyncSessionLocal() as session:
                    await session.execute(update(BotSettings).where(BotSettings.id == 1).values(**account))
                    for position, values in rows:
                        if position.trade_id:
                            await session.execute(
                                update(TradeRecord).where(TradeRecord.id == position.trade_id).values(**values))
                        else:
                            new.append((position, TradeRecord(**values, is_paper_trade=self.paper_trading)))
                    session.add_all(row for _, row in new)
                    await session.merge(risk)
                    await session.commit()
                saved = True
            except Exception:
                logger.exception("Could not save the account (%d trades), trying again in %ds",
                                 len(batch), SAVE_RETRY_SECONDS)
            finally:
                if not saved:
                    self._unsaved = {**batch, **self._unsaved}
            if saved:
                for position, row in new:
                    position.trade_id = row.id
                self.trades_version += bool(batch)
            if not saved and not self._save_failed:
                self._in_background(self._keep_trying_to_save())
            self._save_failed = not saved
        return saved

    async def _keep_trying_to_save(self) -> None:
        while self._save_failed:
            await asyncio.sleep(SAVE_RETRY_SECONDS)
            await self._save()

    # ── Orders ─────────────────────────────────────────────────────────

    async def _buy(self, symbol: str, usd: float, label: str) -> bool:
        """Buy for `usd`, or for the free cash if that is less. False if the order failed."""
        price = self.market_prices[symbol]
        usd = min(usd, self.available_cash() * (1 - 2 * FEE_RATE))
        if usd < MIN_TRADE_USD:
            return True
        filled = await self._fill(symbol, "buy", usd / price, price)
        if filled is None:
            return False
        quantity, price = filled
        if self.paper_trading:
            self.paper_balance -= quantity * price
        else:
            self.real_cash -= quantity * price
            quantity *= 1 - FEE_RATE                    # the exchange keeps its fee in coins
        position = self.active_positions.get(symbol)
        if position is None:
            position = self.active_positions[symbol] = ActivePosition(symbol, label, price, quantity)
        else:
            total = position.quantity + quantity
            position.entry_price = (position.entry_price * position.quantity + price * quantity) / total
            position.quantity = total
        logger.info("Bought %s for $%.2f at %.8g", symbol, quantity * price, price)
        await self._save(position)
        return True

    async def _sell(self, symbol: str, reason: str, usd: Optional[float] = None, save: bool = True) -> bool:
        """Sell a whole position at the current price, or `usd` worth of it. False if nothing was sold."""
        position, price = self.active_positions.get(symbol), self.market_prices.get(symbol)
        if position is None or symbol in self._closing:
            return False
        if not price:
            logger.warning("Cannot sell %s: its price is not known", symbol)
            return False
        quantity = position.quantity if usd is None else min(usd / price, position.quantity)
        if (position.quantity - quantity) * price < MIN_TRADE_USD:
            quantity = position.quantity                # the rest would be too small to sell later
        self._closing.add(symbol)                       # a real order takes time: do not send a second one
        try:
            filled = await self._fill(symbol, "sell", quantity, price)
        finally:
            self._closing.discard(symbol)
        if filled is None:
            return False
        rest = (position.quantity - filled[0]) * price
        quantity, price = filled

        sold = position
        if rest >= MIN_TRADE_USD:
            # The sold part becomes a closed trade of its own
            sold = ActivePosition(symbol, position.strategy, position.entry_price, quantity, opened_at=position.opened_at)
            position.quantity -= quantity
        else:
            position.quantity = quantity
            del self.active_positions[symbol]
        cost, proceeds = sold.entry_price * quantity, price * quantity
        fees = (cost + proceeds) * FEE_RATE             # of the purchase too: it took none from the virtual cash
        pnl = proceeds - cost - fees
        if self.paper_trading:
            self.paper_balance += proceeds - fees
        self.total_realized_pnl += pnl
        now = datetime.now(timezone.utc)
        sold.exit = {"exit_price": price, "profit_loss": round(pnl, 4), "profit_loss_percent": round(pnl / cost * 100, 4),
                     "closed_at": now, "exit_reason": reason}
        if reason in NO_REBUY_REASONS:
            self._no_rebuy[symbol] = now.date()
        logger.info("Sold %s for $%.2f at %.8g, result $%.2f (%s)", symbol, proceeds, price, pnl, reason)
        self._unsaved.update({sold: None, position: None})
        if save:
            await self._save()
        return True

    async def _sell_coins(self, symbols: Iterable[str], reason: str) -> list[str]:
        """Sell whole positions, saved in one step. Returns the coins that could not be sold."""
        held = [s for s in symbols if s in self.active_positions]
        if held:
            await self._refresh_prices(held)            # without an answer, the last known prices count
            for symbol in held:
                await self._sell(symbol, reason, save=False)
            await self._save()
            await self._refresh_real_cash()
        return [s for s in held if s in self.active_positions]

    def _may_buy(self, symbol: str) -> bool:
        """Not on the day the emergency stop or the user sold the coin: the daily rules look only
        at closed days, so they would buy it back at once."""
        return self._no_rebuy.get(symbol) != datetime.now(timezone.utc).date()

    async def _fill(self, symbol: str, side: str, quantity: float, price: float) -> Optional[tuple[float, float]]:
        """Trade now. Returns the traded (quantity, price), or None if nothing was traded."""
        if self.paper_trading:                          # the same money moves, at a slightly worse price
            slip = SLIPPAGE_BPS / 10_000
            return (quantity / (1 + slip), price * (1 + slip)) if side == "buy" else (quantity, price * (1 - slip))
        try:
            await self.exchange.load_markets()
            quantity = float(self.exchange.amount_to_precision(symbol, quantity))
            order = await self._send_order(symbol, side, quantity)
        except Exception:
            logger.exception("The real order to %s %s failed", side, symbol)
            return None
        if order.get("filled") is not None:
            quantity = float(order["filled"])
        if not quantity:
            logger.error("The real order to %s %s was not filled", side, symbol)
            return None
        return quantity, float(order.get("average") or order.get("price") or price)

    async def _send_order(self, symbol: str, side: str, quantity: float) -> dict:
        own_id = uuid.uuid4().hex
        try:
            return await self.exchange.create_order(symbol, "market", side, quantity, None, {"clientOrderId": own_id})
        except ccxt.NetworkError as error:
            # Perhaps only the answer got lost. Ask what became of the order, and never send it twice
            logger.warning("No answer to the order to %s %s, looking it up: %s", side, symbol, error)
            for _ in range(ORDER_LOOKUPS):
                await asyncio.sleep(2)
                try:
                    return await self.exchange.fetch_order(None, symbol, {"clientOrderId": own_id})
                except ccxt.NetworkError:
                    continue
            raise

    # ── Prices ─────────────────────────────────────────────────────────

    def _get_data_exchange(self) -> ccxt.Exchange:
        if self.exchange is not None:
            return self.exchange
        if self._public_exchange is None:
            self._public_exchange = price_feed.public_binance()
        return self._public_exchange

    async def _refresh_prices(self, symbols: Iterable[str]) -> Optional[dict[str, float]]:
        """Get the prices of these coins now, in one request. None if the exchange does not answer."""
        try:
            prices = await price_feed.fetch_prices(self._get_data_exchange(), sorted(symbols))
        except Exception as exc:
            logger.warning("Live price request failed: %s", exc)
            return None
        self.market_prices.update(prices)
        return prices

    async def _refresh_real_cash(self) -> bool:
        """With real money, ask the exchange for the free USDT. False if it does not answer."""
        if self.paper_trading:
            return True
        try:
            balance = await self.exchange.fetch_balance()
        except Exception as exc:
            logger.warning("Could not read the balance: %s", exc)
            return False
        self.real_cash = float(balance.get("USDT", {}).get("free") or 0.0)
        return True

    # ── The loop ───────────────────────────────────────────────────────

    async def _check_emergency_stop(self) -> None:
        for symbol, position in tuple(self.active_positions.items()):
            price = self.market_prices.get(symbol)
            if price and price <= position.stop_loss:
                await self._sell(symbol, "stop_loss")

    async def _trading_loop(self) -> None:
        logger.info("Trading loop started")
        while self.is_running:
            healthy = True
            # Each step on its own: trouble with the daily round must never switch the emergency stop off
            for step in (self._check_emergency_stop, self._refresh_real_cash, self._run_daily_round):
                try:
                    await step()
                except Exception:
                    healthy = False
                    logger.exception("Trading loop error in %s", step.__name__)
            await asyncio.sleep(LOOP_SECONDS if healthy else ERROR_PAUSE_SECONDS)
        logger.info("Trading loop stopped")

    # ── Start, stop and the user's own actions ─────────────────────────

    def connect_exchange(self, name: str, api_key: str, api_secret: str) -> None:
        """The exchange for real orders. Daily prices then come from it as well."""
        exchange_class = getattr(ccxt, name.strip().lower(), None)
        if exchange_class is None:
            logger.error("Unknown EXCHANGE_NAME in .env: %s", name)
            return
        self.exchange = exchange_class({
            "apiKey": api_key, "secret": api_secret, "enableRateLimit": True, "options": {"defaultType": "spot"}})

    def real_trading_problem(self) -> Optional[str]:
        """Why real orders are not possible, or None. They need PAPER_TRADING=false in .env, so a stolen
        login alone cannot start them."""
        if os.getenv("PAPER_TRADING", "true").strip().lower() not in ("false", "0", "no"):
            return "Real trading is locked: set PAPER_TRADING=false in backend/.env"
        if self.exchange is None:
            return "Real trading needs API_KEY and API_SECRET in backend/.env"
        return None

    async def start(self, after_restart: bool = False) -> bool:
        """Load the account and begin to trade. After a restart of the server, only if the bot was running
        with virtual money before. Returns whether it started; raises if the account cannot be read or saved."""
        async with self._lifecycle_lock:
            if self.is_running:
                if after_restart:
                    return False
                raise StartRefused("The bot is already running")
            await self._load_account()
            if after_restart and not self.resume_after_restart:
                return False
            if after_restart and not self.paper_trading:
                logger.warning("The bot was trading real money before the restart. Press Start to resume")
                return False
            problem = None if self.paper_trading else self.real_trading_problem()
            if problem:
                raise StartRefused(problem)
            self.resume_after_restart = True
            if not await self._save():
                self.resume_after_restart = False
                raise RuntimeError("The database cannot be written")
            self._stopping, self.is_running = False, True
            self._main_loop_task = asyncio.create_task(self._trading_loop())
            logger.info("Started with %s money, %d open positions, strategies: %s",
                        "virtual" if self.paper_trading else "REAL", len(self.active_positions),
                        ", ".join(self.active_strategy_names))
            return True

    async def stop(self, close_positions: bool = True) -> list[str]:
        """Stop trading and sell everything. Returns the coins that could not be sold: they stay in the account.
        With close_positions=False (a restart of the server) everything is kept for the next start."""
        async with self._lifecycle_lock:
            was_running, self.is_running, self._stopping = self.is_running, False, True
            unsold: list[str] = []
            if close_positions:
                if not self.account_loaded:
                    await self._load_account()
                self.resume_after_restart = False
                await self._save()                  # before selling: after a crash in between, stay stopped
            await self._end_loop()
            if close_positions:
                unsold = await self._sell_coins(list(self.active_positions), "bot_stopped")
                if unsold:
                    logger.error("Stop: could not sell %s, still in the account", ", ".join(unsold))
            elif self._unsaved:
                await self._save()
            if was_running:
                logger.info("Trading stopped, %d positions kept", len(self.active_positions))
            return unsold

    async def _end_loop(self) -> None:
        if self._main_loop_task:
            # It ends by itself after the current step. Cut off in the middle, a real order could get lost
            await asyncio.wait({self._main_loop_task}, timeout=STOP_WAIT_SECONDS)
            self._main_loop_task.cancel()
            await asyncio.gather(self._main_loop_task, return_exceptions=True)
            self._main_loop_task = None
        if self._round_task:
            self._round_task[1].cancel()
        self._init_round()

    async def close_connections(self) -> None:
        """Only when the server ends: they cannot be used again afterwards."""
        for exchange in (self.exchange, self._public_exchange):
            if exchange is not None:
                await exchange.close()

    async def sell_by_hand(self, symbols: Iterable[str]) -> list[str]:
        """Returns the coins that could not be sold."""
        async with self._lifecycle_lock:
            return await self._sell_coins(symbols, "manual_close")

    async def settings_changed(self) -> bool:
        """Take over what was saved on the Settings page. False if the switch between virtual and real money
        has to wait until the bot is started again."""
        async with self._lifecycle_lock:
            if not self.is_running:
                await self._load_account()
                return True
            async with AsyncSessionLocal() as session:
                settings = await get_settings(session)
            self.active_strategy_names = selected_strategies(settings.active_strategies)
            self.risk_manager.max_drawdown_percent = settings.max_drawdown_percent
            return settings.paper_trading_enabled == self.paper_trading

    async def set_paper_balance(self, cash: float) -> None:
        self.paper_balance = cash
        await self.reset_drawdown()

    async def reset_drawdown(self) -> None:
        """Measure the drawdown from today's value on, and buy again right away."""
        self.risk_manager.reset(self.portfolio_value())
        self.repeat_round()
        await self._save()


trading_engine = TradingEngine()
