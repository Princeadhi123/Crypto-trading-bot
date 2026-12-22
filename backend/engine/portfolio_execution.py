"""
Live / paper execution of target-weight strategies (mixin for TradingEngine).

Once per closed daily candle the active strategies' target weights are averaged
and the account is traded to that blend: sells first, then buys, skipping drift
below the rebalance threshold. The trade rule is the simulator's `trade_mask`.
Emergency stops stay with the engine's one-second exit check.
"""
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import numpy as np
from sqlalchemy import update

from engine.candles import LIVE_SYMBOLS
from engine.entry_signal import EntrySignal
from engine.portfolio_backtester import MIN_TRADE_USD, trade_mask
from engine.risk_manager import PositionSizeResult
from engine.strategies.base_strategy import BaseStrategy
from models.database import AsyncSessionLocal, BotSettings, TradeRecord

logger = logging.getLogger(__name__)

FEE_RATE = 0.001
MIN_COVERAGE = 0.8            # do not trade on a partial download: missing coins would look like exits
RETRY_SECONDS = 60
NO_TARGET_MULTIPLE = 10.0     # placeholder take-profit; exits come from the weights


class PortfolioExecutionMixin:
    def _init_portfolio_state(self):
        self._portfolio_key: Optional[tuple] = None        # (candle date, strategies) already traded
        self._portfolio_task: Optional[asyncio.Task] = None
        self._portfolio_retry_at = 0.0
        self.portfolio_plan: dict = {}

    def _portfolio_members(self, registry: dict) -> dict:
        """Active strategies to blend, or {} when no portfolio strategy is active."""
        active = {k: s for k, s in registry.items() if k in self.active_strategy_names and s.enabled}
        return active if any(getattr(s, "is_portfolio", False) for s in active.values()) else {}

    def price_symbols(self) -> set[str]:
        """Extra symbols whose live price the background loop must keep fresh."""
        return set(self.active_positions) | (set(LIVE_SYMBOLS) if self._portfolio_mode else set())

    @property
    def _portfolio_mode(self) -> bool:
        from engine.trading_engine import STRATEGY_REGISTRY
        return bool(self._portfolio_members(STRATEGY_REGISTRY))

    async def _run_portfolio_cycle(self, members: dict):
        candle = (datetime.now(timezone.utc) - timedelta(days=1)).date()
        key = (candle, tuple(sorted(members)))
        if self._portfolio_key == key:
            return
        loop = asyncio.get_running_loop()
        if self._portfolio_task is None:
            if loop.time() >= self._portfolio_retry_at:
                # Runs beside the loop: an LLM call may take a minute and must not delay stops
                self._portfolio_task = asyncio.create_task(self._compute_targets(members, candle))
            return
        if not self._portfolio_task.done():
            return
        task, self._portfolio_task = self._portfolio_task, None
        try:
            targets = task.result()
        except Exception:
            logger.exception("Portfolio targets failed, retrying in %ds", RETRY_SECONDS)
            targets = None
        if (targets is None or self.portfolio_plan.get("key") != key
                or not await self._refresh_trade_prices(targets)):
            self._portfolio_retry_at = loop.time() + RETRY_SECONDS
            return
        await self._rebalance_to(targets, " + ".join(s.name for s in members.values()),
                                 min(getattr(s, "rebalance_threshold", 0.2) for s in members.values()))
        self._portfolio_key = key

    async def _compute_targets(self, members: dict, candle) -> Optional[dict[str, float]]:
        raw = await asyncio.gather(*[self._fetch_ohlcv(s, "1d") for s in LIVE_SYMBOLS])
        frames = {}
        for symbol, frame in zip(LIVE_SYMBOLS, raw):
            closed = BaseStrategy.drop_unclosed_candle(frame, 86_400) if frame is not None else None
            if closed is not None and len(closed) and closed["timestamp"].iloc[-1].date() == candle:
                frames[symbol] = closed
        if len(frames) < MIN_COVERAGE * len(LIVE_SYMBOLS) or "BTC/USDT" not in frames:
            logger.warning("Portfolio: only %d of %d coins have the %s candle, waiting",
                           len(frames), len(LIVE_SYMBOLS), candle)
            return None
        per_strategy = {}
        for key, strategy in members.items():
            per_strategy[key] = await asyncio.to_thread(strategy.target_weights, frames)
        blend = {s: sum(w.get(s, 0.0) for w in per_strategy.values()) / len(per_strategy) for s in frames}
        self.portfolio_plan = {
            "key": (candle, tuple(sorted(members))), "candle": str(candle),
            "computed_at": datetime.now(timezone.utc).isoformat(), "coins_checked": len(frames),
            "targets": {s: round(w, 4) for s, w in sorted(blend.items(), key=lambda kv: -kv[1]) if w > 0},
            "by_strategy": {k: {s: round(x, 4) for s, x in w.items() if x > 0} for k, w in per_strategy.items()},
        }
        logger.info("Portfolio targets for %s: %.0f%% invested in %d coins", candle,
                    100 * sum(blend.values()), len(self.portfolio_plan["targets"]))
        return blend

    async def _refresh_trade_prices(self, targets: dict[str, float]) -> bool:
        """Get the price of every coin about to be traded now. False if that failed: do not trade."""
        symbols = sorted({s for s, w in targets.items() if w > 0} | set(self.active_positions))
        if not symbols:
            return True
        try:
            tickers = await self._get_data_exchange().fetch_tickers(symbols)
        except Exception as exc:
            logger.warning("Portfolio: no live prices (%s), not trading, retrying in %ds", exc, RETRY_SECONDS)
            return False
        for symbol in symbols:
            last = (tickers.get(symbol) or {}).get("last")
            position = self.active_positions.get(symbol)
            if last:
                self.market_prices[symbol] = float(last)
                if position:
                    position.current_price = float(last)
            elif position is None:
                self.market_prices.pop(symbol, None)          # unknown price: skip this buy
                logger.warning("Portfolio: no live price for %s, skipping it", symbol)
        return True

    async def _rebalance_to(self, targets: dict[str, float], label: str, threshold: float):
        value = self._compute_portfolio_value()
        self.risk_manager.update_peak_portfolio_value(value)
        symbols = [s for s in targets if self.market_prices.get(s)]
        want = np.array([max(targets[s], 0.0) * value for s in symbols])
        have = np.array([self.active_positions[s].quantity * self.market_prices[s]
                         if s in self.active_positions else 0.0 for s in symbols])
        orders = [(s, w, h) for s, w, h, go in zip(symbols, want, have, trade_mask(want, have, threshold)) if go]
        for symbol, target, held in orders:
            if target < held and symbol in self.active_positions and symbol not in self._closing:
                await self._reduce_position(symbol, None if target == 0 else held - target)
        await self._maybe_refresh_live_balance()          # sale proceeds are spendable now
        if self.risk_manager.is_drawdown_circuit_breaker_triggered(value):
            logger.warning("Portfolio: circuit breaker active, no buys")
        else:
            for symbol, target, held in orders:
                if target > held:
                    await self._increase_position(symbol, target - held, label)
        for symbol, position in self.active_positions.items():
            if targets.get(symbol, 0) > 0:
                position.strategy = label
        await self._save_paper_balance()

    async def _increase_position(self, symbol: str, usd: float, label: str):
        price = self.market_prices[symbol]
        cash = self.paper_balance if self.paper_trading else self._cached_live_balance
        usd = min(usd, cash * (1 - 2 * FEE_RATE))
        if usd < MIN_TRADE_USD:
            return
        quantity = usd / price
        if not self.paper_trading:
            if self.exchange is None:
                return
            quantity = float(self.exchange.amount_to_precision(symbol, quantity))
            signal = EntrySignal(
                symbol=symbol, direction="BUY", composite_confidence=1.0, agreeing_strategies=[label],
                disagreeing_strategies=[], weighted_entry_price=price, suggested_stop_loss=price * 0.75,
                suggested_take_profit=price * NO_TARGET_MULTIPLE, raw_signals=[])
            sizing = PositionSizeResult(allowed=True, quantity=quantity, position_value=usd, risk_amount=0.0)
            try:
                filled = await self._execute_live_entry_order(signal, sizing)
            except Exception:
                logger.exception("Portfolio buy failed for %s", symbol)
                return
            if filled is None:
                return
            quantity, price = filled
            self._cached_live_balance -= quantity * price
        else:
            self.paper_balance -= quantity * price

        from engine.trading_engine import ActivePosition
        position = self.active_positions.get(symbol)
        is_new = position is None
        if is_new:
            position = ActivePosition(trade_id=0, symbol=symbol, side="BUY", strategy=label, entry_price=price,
                                      quantity=quantity, stop_loss=0.0, take_profit=0.0)
            self.active_positions[symbol] = position
        else:
            total = position.quantity + quantity
            position.entry_price = (position.entry_price * position.quantity + price * quantity) / total
            position.quantity = total
        position.current_price = price
        position.stop_loss = round(position.entry_price * 0.75, 10)
        position.take_profit = round(position.entry_price * NO_TARGET_MULTIPLE, 10)
        position.initial_stop_loss = position.stop_loss
        self.total_trades_today += 1
        self.total_signals_today += 1
        await self._save_position(position)
        self.recent_signals.insert(0, {
            "symbol": symbol, "strategy": label, "signal_type": "BUY", "strength": 1.0, "price": price,
            "timestamp": datetime.now(timezone.utc).isoformat(), "details": {"strategy": label}})
        self.recent_signals = self.recent_signals[:50]
        await self._broadcast("new_trade", {"symbol": symbol, "side": "BUY", "strategy": label,
                                            "entry_price": price, "quantity": quantity, "confidence": 1.0,
                                            "added_to_position": not is_new})

    async def _reduce_position(self, symbol: str, usd: Optional[float]):
        """Sell `usd` worth of a position, or all of it when usd is None."""
        position, price = self.active_positions[symbol], self.market_prices[symbol]
        if usd is None:
            await self._close_position(symbol, price, "signal_exit")
            return
        from engine.trading_engine import ActivePosition
        part = ActivePosition(trade_id=0, symbol=symbol, side="BUY", strategy=position.strategy,
                              entry_price=position.entry_price, quantity=min(usd / price, position.quantity),
                              stop_loss=position.stop_loss, take_profit=position.take_profit)
        part.opened_at = position.opened_at
        if not self.paper_trading:
            if self.exchange is None:
                return
            part.quantity = float(self.exchange.amount_to_precision(symbol, part.quantity))
            try:
                sold = await self._execute_market_close(part, symbol, price, "sell")
            except Exception:
                logger.exception("Portfolio sell failed for %s", symbol)
                return
            if sold is None:
                return
            price, part.quantity = sold
        pnl, fee, pnl_percent, _ = self._calculate_close_pnl(part, price)
        if self.paper_trading:
            self.paper_balance += price * part.quantity - fee
        position.quantity -= part.quantity
        self._update_close_metrics(part, pnl, pnl_percent)
        try:
            async with AsyncSessionLocal() as session:
                session.add(TradeRecord(
                    symbol=symbol, side="BUY", strategy=part.strategy, entry_price=part.entry_price,
                    exit_price=price, quantity=part.quantity, stop_loss_price=part.stop_loss,
                    take_profit_price=part.take_profit, status="closed", is_paper_trade=self.paper_trading,
                    profit_loss=round(pnl, 4), profit_loss_percent=round(pnl_percent, 4), exit_reason="rebalance",
                    opened_at=part.opened_at, closed_at=datetime.now(timezone.utc)))
                await session.commit()
        except Exception:
            logger.exception("Could not record partial sale of %s", symbol)
        await self._save_position(position)
        await self._broadcast("trade_closed", {"symbol": symbol, "exit_price": price, "pnl": round(pnl, 4),
                                               "pnl_percent": round(pnl_percent, 4), "reason": "rebalance"})

    async def _save_position(self, position):
        """Insert or update the open trade row behind a position."""
        fields = {"strategy": position.strategy, "entry_price": position.entry_price, "quantity": position.quantity,
                  "stop_loss_price": position.stop_loss, "take_profit_price": position.take_profit}
        try:
            async with AsyncSessionLocal() as session:
                if position.trade_id:
                    await session.execute(update(TradeRecord).where(TradeRecord.id == position.trade_id).values(**fields))
                    await session.commit()
                    return
                trade = TradeRecord(symbol=position.symbol, side=position.side, status="open",
                                    is_paper_trade=self.paper_trading, notes="portfolio target",
                                    signal_features=json.dumps({"candle": self.portfolio_plan.get("candle")}), **fields)
                session.add(trade)
                await session.commit()
                await session.refresh(trade)
                position.trade_id = trade.id
        except Exception:
            logger.exception("DB write failed for %s, position tracked in memory only", position.symbol)

    async def _save_paper_balance(self):
        """Keep the stored cash in step with open positions, so a crash does not double count them."""
        if not self.paper_trading:
            return
        try:
            async with AsyncSessionLocal() as session:
                await session.execute(update(BotSettings).where(BotSettings.id == 1)
                                      .values(paper_balance=round(self.paper_balance, 8)))
                await session.commit()
        except Exception:
            logger.exception("Could not save the paper balance")
