import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Optional
import ccxt.async_support as ccxt
import pandas as pd
from sqlalchemy import update, select

from models.database import TradeRecord, AsyncSessionLocal, BotSettings
from engine.risk_manager import RiskManager
from engine.entry_signal import EntrySignal
from engine.strategy_performance_tracker import StrategyPerformanceTracker
from engine.twap_executor import TwapExecutor
from engine.portfolio_execution import PortfolioExecutionMixin
from engine.strategies.btc_trend_strategy import BtcTrendStrategy
from engine.strategies.donchian_strategy import DonchianEnsembleStrategy
from engine.strategies.encoder_strategy import EncoderFilterStrategy
from engine.strategies.llm_strategy import LLMOverseerStrategy
from engine.strategies.trend_mix_strategy import TrendMixStrategy

logger = logging.getLogger(__name__)

TRADE_FEE_RATE = 0.001
TWAP_THRESHOLD_PCT = 0.02
BTC_USDT = "BTC/USDT"

# Only strategies that were profitable on real Binance history (see README).
# Each runs on its own closed-candle feed with its own entry/exit rules.
STRATEGY_REGISTRY = {
    "btc_trend": BtcTrendStrategy(),     # daily BTC+ETH trend filter — whole-portfolio allocation
    "trend_mix": TrendMixStrategy(),      # half BTC+ETH Trend, half the faster 50-day rule
    # Target-weight strategies over the ~20 most traded coins (engine/portfolio_execution.py)
    "donchian": DonchianEnsembleStrategy(),   # nine breakout models averaged
    "encoder": EncoderFilterStrategy(),    # Transformer encoder trained on after-cost Sharpe
    "llm_overseer": LLMOverseerStrategy(),    # five open-weight LLMs scale the trend positions weekly
}
STRATEGY_LABELS = {key: strategy.name for key, strategy in STRATEGY_REGISTRY.items()}
STRATEGY_NAMES = set(STRATEGY_LABELS.values())
STRATEGY_BY_NAME = {strategy.name: strategy for strategy in STRATEGY_REGISTRY.values()}

ALLOCATION_CASH_BUFFER = 0.99   # keep 1% of free cash for fees
MIN_NOTIONAL_USD = 5.0
OHLCV_LIMIT = 1000                 # candles per fetch — EMA/SMA-200 fully warmed up
LOOP_INTERVAL_SECONDS = 1          # exit checks + dashboard updates
CANDLE_CACHE_SECONDS = 60          # 4h / 1d candles change slowly — refetch at most this often


class ActivePosition:
    def __init__(self, trade_id: int, symbol: str, side: str, strategy: str,
                 entry_price: float, quantity: float, stop_loss: float, take_profit: float):
        self.trade_id = trade_id
        self.symbol = symbol
        self.side = side
        self.strategy = strategy
        self.entry_price = entry_price
        self.quantity = quantity
        self.stop_loss = stop_loss
        self.initial_stop_loss = stop_loss
        self.take_profit = take_profit
        self.current_price = entry_price
        self.highest_price = entry_price
        self.lowest_price = entry_price
        self.trailing_stop_activated = False
        self.opened_at = datetime.now(timezone.utc)

    @property
    def unrealized_pnl(self) -> float:
        if self.side == "BUY":
            return (self.current_price - self.entry_price) * self.quantity
        return (self.entry_price - self.current_price) * self.quantity

    @property
    def unrealized_pnl_percent(self) -> float:
        cost = self.entry_price * self.quantity
        if cost == 0:
            return 0.0
        return (self.unrealized_pnl / cost) * 100


class TradingEngine(PortfolioExecutionMixin):
    def __init__(self):
        self.is_running = False
        self.paper_trading = True
        self.paper_balance = 10000.0
        self.active_positions: dict[str, ActivePosition] = {}
        self.risk_manager = RiskManager()
        self.performance_tracker = StrategyPerformanceTracker(rolling_window=30)
        self.twap_executor = TwapExecutor(default_slices=5, default_interval_seconds=10.0)
        self.exchange: Optional[ccxt.Exchange] = None
        self.active_symbols: list[str] = [BTC_USDT]
        self.active_strategy_names: list[str] = ["btc_trend"]
        self.total_realized_pnl = 0.0
        self.total_trades_today = 0
        self.total_signals_today = 0
        self.start_time = time.time()
        self.last_tick: Optional[datetime] = None
        self.ohlcv_cache: dict[str, pd.DataFrame] = {}
        self._ohlcv_cache_time: dict[str, float] = {}
        self._cached_live_balance: float = 0.0
        self.recent_signals: list[dict] = []
        self.market_prices: dict[str, float] = {}
        self._main_loop_task: Optional[asyncio.Task] = None
        self._broadcast_callback = None
        # Public (keyless) exchange client for market data — lets paper trading run
        # on REAL candles without API keys
        self._public_data_exchange: Optional[ccxt.Exchange] = None
        self._lifecycle_lock = asyncio.Lock()        # one start or stop at a time
        self._closing: set[str] = set()              # symbols with a sell order in progress
        self._counter_day = datetime.now(timezone.utc).date()
        self._init_portfolio_state()

    def set_broadcast_callback(self, callback):
        self._broadcast_callback = callback

    async def _broadcast(self, event_type: str, data: dict):
        if self._broadcast_callback:
            await self._broadcast_callback(event_type, data)

    async def load_initial_balance(self):
        """Load paper balance and realized PnL from database on startup so dashboard shows correct values before bot starts."""
        try:
            async with AsyncSessionLocal() as session:
                result = await session.execute(select(BotSettings).where(BotSettings.id == 1))
                settings = result.scalar_one_or_none()
                if settings and settings.paper_trading_enabled:
                    self.paper_balance = settings.paper_balance
                    logger.info("Loaded initial paper balance from DB: $%.2f", self.paper_balance)
        except Exception as exc:
            logger.warning("Failed to load initial balance from DB: %s — using default $10,000", exc)
        
        # Load all-time realized PnL (cumulative from all closed trades)
        try:
            from sqlalchemy import func as _sa_func
            async with AsyncSessionLocal() as session:
                result = await session.execute(
                    select(_sa_func.sum(TradeRecord.profit_loss)).where(
                        TradeRecord.status == "closed",
                        TradeRecord.is_paper_trade == self.paper_trading,
                    )
                )
                self.total_realized_pnl = float(result.scalar() or 0.0)
                logger.info("Loaded all-time realized PnL from DB: $%.2f", self.total_realized_pnl)
        except Exception as exc:
            logger.warning("Failed to load realized PnL from DB: %s — using default $0.00", exc)

    async def initialize_exchange(self, exchange_name: str, api_key: str = "", api_secret: str = ""):
        await asyncio.sleep(0)
        try:
            exchange_class = getattr(ccxt, exchange_name.lower(), None)
            if exchange_class is None:
                logger.error("Unknown exchange: %s", exchange_name)
                return False
            self.exchange = exchange_class({
                "apiKey": api_key,
                "secret": api_secret,
                "enableRateLimit": True,
                "options": {"defaultType": "spot"},
            })
            logger.info("Exchange %s initialized", exchange_name)
            return True
        except Exception:
            logger.exception("Exchange init failed")
            return False

    def _get_data_exchange(self) -> Optional[ccxt.Exchange]:
        """Returns an exchange usable for market data. Prefers the authenticated
        exchange; falls back to a public keyless Binance client so paper trading
        analyses REAL candles instead of simulated random walks."""
        if self.exchange is not None:
            return self.exchange
        if self._public_data_exchange is None:
            try:
                self._public_data_exchange = ccxt.binance({
                    "enableRateLimit": True,
                    "options": {"defaultType": "spot"},
                })
                logger.info("Public market-data exchange initialized (paper mode uses real candles)")
            except Exception as exc:
                logger.warning("Could not create public data exchange: %s", exc)
                return None
        return self._public_data_exchange

    async def _fetch_ohlcv(self, symbol: str, timeframe: str) -> Optional[pd.DataFrame]:
        """Real candles only — strategies never trade on simulated data. On a fetch
        error the last cached candles are returned (or None)."""
        cache_key = f"{symbol}_{timeframe}"
        cached = self.ohlcv_cache.get(cache_key)
        if cached is not None and (time.time() - self._ohlcv_cache_time.get(cache_key, 0)) < CANDLE_CACHE_SECONDS:
            return cached
        data_exchange = self._get_data_exchange()
        if data_exchange is None:
            return cached
        try:
            raw_data = await data_exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=OHLCV_LIMIT)
        except Exception as exc:
            logger.warning("OHLCV fetch failed for %s %s: %s", symbol, timeframe, exc)
            return cached
        if not raw_data:
            return cached
        dataframe = pd.DataFrame(raw_data, columns=["timestamp", "open", "high", "low", "close", "volume"])
        dataframe["timestamp"] = pd.to_datetime(dataframe["timestamp"], unit="ms")
        self.ohlcv_cache[cache_key] = dataframe
        self._ohlcv_cache_time[cache_key] = time.time()
        return dataframe

    async def _fetch_current_price(self, symbol: str) -> Optional[float]:
        # Prefer the live price kept fresh by main.py's background refresh loop
        live_price = self.market_prices.get(symbol)
        if live_price and live_price > 0:
            return float(live_price)
        try:
            data_exchange = self._get_data_exchange()
            if data_exchange:
                ticker = await data_exchange.fetch_ticker(symbol)
                return ticker["last"]
        except Exception:
            pass
        return None

    async def _prepare_entry_signal(self, es: EntrySignal) -> Optional[EntrySignal]:
        """Handle reversals, side checks and paper price snapping. Returns None if entry should abort."""
        existing_pos = self.active_positions.get(es.symbol)
        if existing_pos is not None:
            if existing_pos.side != es.direction:
                logger.info("Reversal %s: closing existing %s before opening %s",
                            es.symbol, existing_pos.side, es.direction)
                await self._close_position(es.symbol, es.weighted_entry_price, "reversal")
                if es.symbol in self.active_positions:
                    logger.warning("Reversal aborted for %s: close failed, original position still active", es.symbol)
                    return None
            else:
                return None
        if not self.paper_trading and self.exchange is not None and es.direction == "SELL":
            logger.warning("Blocked SELL %s: spot exchange cannot open short positions", es.symbol)
            return None
        if self.paper_trading:
            live_px = self.market_prices.get(es.symbol)
            if live_px and live_px > 0 and es.weighted_entry_price > 0:
                scale = live_px / es.weighted_entry_price
                return EntrySignal(
                    symbol=es.symbol, direction=es.direction,
                    composite_confidence=es.composite_confidence,
                    agreeing_strategies=es.agreeing_strategies,
                    disagreeing_strategies=es.disagreeing_strategies,
                    weighted_entry_price=live_px,
                    suggested_stop_loss=round(es.suggested_stop_loss * scale, 8),
                    suggested_take_profit=round(es.suggested_take_profit * scale, 8),
                    raw_signals=es.raw_signals,
                )
        return es

    def _size_entry(self, es: EntrySignal, portfolio_value: float) -> Optional[object]:
        """Run risk sizing and exchange precision checks. Returns sizing result or None if rejected."""
        best_kelly = max((self.performance_tracker.get_kelly_fraction(s.strategy_name)
                          for s in es.raw_signals), default=0.02)
        strategy_label = es.agreeing_strategies[0] if es.agreeing_strategies else ""
        strategy = STRATEGY_BY_NAME.get(strategy_label)
        allocation = (strategy.allocation_per_symbol(self.active_symbols)
                      if hasattr(strategy, "allocation_per_symbol") else None)
        sizing = self.risk_manager.calculate_position_size(
            portfolio_value=portfolio_value, entry_price=es.weighted_entry_price,
            stop_loss_price=es.suggested_stop_loss, signal_confidence=es.final_confidence,
            open_positions_count=len(self.active_positions), open_symbols=self.active_positions.keys(),
            symbol=es.symbol, side=es.direction, kelly_fraction=best_kelly,
            take_profit_price=es.suggested_take_profit,
            allocation_fraction=allocation,
        )
        if not sizing.allowed:
            logger.info("Rejected %s: %s", es.symbol, sizing.rejection_reason)
            return None
        if allocation is not None and not self._fit_allocation_to_cash(es, sizing):
            return None
        if not self.paper_trading and self.exchange is not None:
            try:
                sizing.quantity = float(self.exchange.amount_to_precision(es.symbol, sizing.quantity))
                if sizing.quantity <= 0:
                    logger.warning("Rejected %s: quantity rounds to zero after exchange precision", es.symbol)
                    return None
            except Exception:
                pass
            post_precision_value = sizing.quantity * es.weighted_entry_price
            if post_precision_value < 5.0:
                logger.warning("Rejected %s: post-precision value $%.2f below MIN_NOTIONAL $5.00",
                               es.symbol, post_precision_value)
                return None
        return sizing

    def _fit_allocation_to_cash(self, es: EntrySignal, sizing: object) -> bool:
        """An allocation target is a share of the whole portfolio, so when the other
        coin has grown it can exceed the free cash. Buy what the cash allows
        (keeping 1% for fees) instead of failing on every loop."""
        cash = self.paper_balance if self.paper_trading else self._cached_live_balance
        affordable = cash * ALLOCATION_CASH_BUFFER
        if sizing.position_value <= affordable:
            return True
        if affordable < MIN_NOTIONAL_USD:
            logger.info("Skipped %s: only $%.2f cash free for the allocation", es.symbol, cash)
            return False
        scale = affordable / sizing.position_value
        sizing.quantity = round(sizing.quantity * scale, 6)
        sizing.position_value = round(affordable, 2)
        sizing.risk_amount = round(sizing.risk_amount * scale, 2)
        logger.info("Allocation for %s reduced to free cash: $%.2f", es.symbol, affordable)
        return True

    async def _execute_twap_entry(
        self, es: EntrySignal, sizing: object, order_side: str
    ) -> Optional[tuple[float, float]]:
        twap_order = self.twap_executor.create_order(
            es.symbol, order_side, sizing.quantity,
            exchange=self.exchange, price=es.weighted_entry_price
        )
        twap_order = await self.twap_executor.execute_order(
            twap_order, self._fetch_current_price, exchange=self.exchange
        )
        actual_price = twap_order.avg_fill_price if twap_order.avg_fill_price is not None else es.weighted_entry_price
        fill_quantity = twap_order.total_filled if twap_order.total_filled is not None else sizing.quantity
        if fill_quantity == 0:
            logger.error("TWAP entry zero-filled for %s — aborting position open", es.symbol)
            return None
        return fill_quantity, actual_price

    async def _execute_market_entry(
        self, es: EntrySignal, sizing: object, order_side: str
    ) -> Optional[tuple[float, float]]:
        order = await self.exchange.create_market_order(es.symbol, order_side, sizing.quantity)
        actual_price = float(order.get("average") or order.get("price") or es.weighted_entry_price)
        _raw = order.get("filled")
        _filled = float(_raw) if _raw is not None else sizing.quantity
        if _filled == 0:
            logger.error("Market entry zero-filled for %s — aborting position open", es.symbol)
            return None
        fill_quantity = _filled * (1 - TRADE_FEE_RATE) if es.direction == "BUY" else _filled
        return fill_quantity, actual_price

    async def _execute_live_entry_order(
        self, es: EntrySignal, sizing: object
    ) -> Optional[tuple[float, float]]:
        order_side = "buy" if es.direction == "BUY" else "sell"
        portfolio_value_now = self._compute_portfolio_value()
        if sizing.position_value >= portfolio_value_now * TWAP_THRESHOLD_PCT:
            return await self._execute_twap_entry(es, sizing, order_side)
        return await self._execute_market_entry(es, sizing, order_side)

    async def _execute_entry_order(
        self, es: EntrySignal, sizing: object
    ) -> Optional[tuple[float, float, EntrySignal]]:
        """Execute paper or live entry order. Returns (fill_quantity, actual_price, updated_es)."""
        fill_quantity = sizing.quantity
        if self.paper_trading:
            if self.paper_balance < sizing.position_value:
                return None
            self.paper_balance -= sizing.position_value
            return fill_quantity, es.weighted_entry_price, es
        if self.exchange is None:
            return None
        try:
            fill_quantity, actual_price = await self._execute_live_entry_order(es, sizing)
        except Exception:
            logger.exception("Live order submission failed for %s", es.symbol)
            return None
        logger.info("Live order filled: %s %s qty=%.6f @ %.4f", es.direction, es.symbol, fill_quantity, actual_price)
        updated_es = EntrySignal(
            symbol=es.symbol, direction=es.direction,
            composite_confidence=es.composite_confidence,
            agreeing_strategies=es.agreeing_strategies,
            disagreeing_strategies=es.disagreeing_strategies,
            weighted_entry_price=actual_price,
            suggested_stop_loss=es.suggested_stop_loss,
            suggested_take_profit=es.suggested_take_profit,
            raw_signals=es.raw_signals,
        )
        return fill_quantity, actual_price, updated_es

    async def _execute_entry_signal(self, es: EntrySignal):
        es = await self._prepare_entry_signal(es)
        if es is None:
            return
        portfolio_value = self._compute_portfolio_value()
        self.risk_manager.update_peak_portfolio_value(portfolio_value)
        sizing = self._size_entry(es, portfolio_value)
        if sizing is None:
            return

        result = await self._execute_entry_order(es, sizing)
        if result is None:
            return
        fill_quantity, _, es = result

        label = " + ".join(es.agreeing_strategies)
        position = ActivePosition(
            trade_id=0, symbol=es.symbol, side=es.direction, strategy=label,
            entry_price=es.weighted_entry_price, quantity=fill_quantity,
            stop_loss=es.suggested_stop_loss, take_profit=es.suggested_take_profit,
        )
        self.active_positions[es.symbol] = position
        self.total_trades_today += 1
        try:
            async with AsyncSessionLocal() as session:
                trade = TradeRecord(
                    symbol=es.symbol, side=es.direction, strategy=label,
                    entry_price=es.weighted_entry_price, quantity=fill_quantity,
                    stop_loss_price=es.suggested_stop_loss, take_profit_price=es.suggested_take_profit,
                    status="open", is_paper_trade=self.paper_trading,
                    notes=f"conf={es.final_confidence:.3f}",
                    signal_features=json.dumps({"signal_details": [s.details for s in es.raw_signals]}),
                )
                session.add(trade)
                await session.commit()
                await session.refresh(trade)
                position.trade_id = trade.id
        except Exception:
            logger.exception("DB write failed for %s entry — position tracked in memory without DB record", es.symbol)
        await self._save_paper_balance()
        self.recent_signals.insert(0, {"symbol": es.symbol, "strategy": label,
            "signal_type": es.direction, "strength": es.final_confidence,
            "price": es.weighted_entry_price, "timestamp": es.timestamp.isoformat(),
            "details": {"strategy": label}})
        self.recent_signals = self.recent_signals[:50]
        await self._broadcast("new_trade", {"symbol": es.symbol, "side": es.direction,
            "strategy": label, "entry_price": es.weighted_entry_price,
            "quantity": sizing.quantity, "confidence": es.final_confidence})

    def _get_long_exit_decision(self, position: ActivePosition, current_price: float) -> tuple[bool, str]:
        if current_price <= position.stop_loss:
            return True, "trailing_stop" if position.trailing_stop_activated else "stop_loss"
        if current_price >= position.take_profit:
            return True, "take_profit"
        return False, ""

    def _get_short_exit_decision(self, position: ActivePosition, current_price: float) -> tuple[bool, str]:
        if current_price >= position.stop_loss:
            return True, "trailing_stop" if position.trailing_stop_activated else "stop_loss"
        if current_price <= position.take_profit:
            return True, "take_profit"
        return False, ""

    def _get_exit_decision(self, position: ActivePosition, current_price: float) -> tuple[bool, str]:
        """Return (should_close, reason) for a single position."""
        if position.side == "BUY":
            return self._get_long_exit_decision(position, current_price)
        return self._get_short_exit_decision(position, current_price)

    async def _persist_stop_updates(self, stop_updates: list[tuple[int, float]]):
        """Batch-persist trailing stop changes so restarts load the tight stop."""
        try:
            async with AsyncSessionLocal() as _s:
                for _tid, _new_stop in stop_updates:
                    await _s.execute(
                        update(TradeRecord)
                        .where(TradeRecord.id == _tid)
                        .values(stop_loss_price=_new_stop)
                    )
                await _s.commit()
        except Exception as _exc:
            logger.warning("Failed to persist trailing stop updates: %s", _exc)

    async def _check_exit_conditions(self):
        """Stop-loss / take-profit checks against the live price. Trailing stops are
        ratcheted by each strategy in _run_trend_cycle."""
        symbols_to_close = []
        # Snapshot to avoid RuntimeError if the dict is mutated while awaiting
        for symbol, position in tuple(self.active_positions.items()):
            if symbol not in self.active_symbols:
                fetched = await self._fetch_current_price(symbol)
                if fetched:
                    self.market_prices[symbol] = fetched
            current_price = self.market_prices.get(symbol, position.current_price)
            position.current_price = current_price
            should_close, close_reason = self._get_exit_decision(position, current_price)
            if should_close:
                symbols_to_close.append((symbol, current_price, close_reason))
        for symbol, exit_price, reason in symbols_to_close:
            await self._close_position(symbol, exit_price, reason)

    def _calculate_close_pnl(self, position: ActivePosition, exit_price: float) -> tuple[float, float, float, float]:
        """Return (pnl, fee, pnl_percent, cost_basis) for a position close at exit_price."""
        if position.side == "BUY":
            pnl = (exit_price - position.entry_price) * position.quantity
        else:
            pnl = (position.entry_price - exit_price) * position.quantity
        fee = (position.entry_price + exit_price) * position.quantity * TRADE_FEE_RATE
        pnl -= fee
        cost_basis = position.entry_price * position.quantity
        pnl_percent = (pnl / cost_basis * 100) if cost_basis > 0 else 0.0
        return pnl, fee, pnl_percent, cost_basis

    def _apply_paper_close(self, position: ActivePosition, exit_price: float, fee: float, pnl: float):
        if position.side == "BUY":
            self.paper_balance += exit_price * position.quantity - fee
        else:
            self.paper_balance += (position.entry_price * position.quantity) + pnl
        self.active_positions.pop(position.symbol)

    async def _sync_partial_fill_qty(self, position: ActivePosition):
        if position.trade_id:
            try:
                async with AsyncSessionLocal() as _s:
                    await _s.execute(
                        update(TradeRecord)
                        .where(TradeRecord.id == position.trade_id)
                        .values(quantity=position.quantity)
                    )
                    await _s.commit()
            except Exception:
                logger.exception("Failed to sync partial fill qty for %s", position.symbol)

    async def _execute_twap_close(
        self, position: ActivePosition, symbol: str, exit_price: float, close_side: str
    ) -> Optional[tuple[float, float]]:
        twap_order = self.twap_executor.create_order(
            symbol, close_side, position.quantity,
            exchange=self.exchange, price=exit_price
        )
        twap_order = await self.twap_executor.execute_order(
            twap_order, self._fetch_current_price, exchange=self.exchange
        )
        exit_price = twap_order.avg_fill_price if twap_order.avg_fill_price is not None else exit_price
        closed_qty = twap_order.total_filled if twap_order.total_filled is not None else position.quantity
        if closed_qty == 0:
            logger.error("TWAP exit zero-filled for %s — position left active", symbol)
            return None
        return exit_price, closed_qty

    async def _execute_market_close(
        self, position: ActivePosition, symbol: str, exit_price: float, close_side: str
    ) -> Optional[tuple[float, float]]:
        order = await self.exchange.create_market_order(symbol, close_side, position.quantity)
        exit_price = float(order.get("average") or order.get("price") or exit_price)
        filled = order.get("filled")
        closed_qty = float(filled) if filled is not None else position.quantity
        if closed_qty == 0:
            logger.error("Market exit zero-filled for %s — position left active", symbol)
            return None
        return exit_price, closed_qty

    def _compute_live_close_pnl(
        self, position: ActivePosition, exit_price: float, closed_qty: float, cost_basis: float
    ) -> tuple[float, float]:
        if position.side == "BUY":
            pnl = (exit_price - position.entry_price) * closed_qty
        else:
            pnl = (position.entry_price - exit_price) * closed_qty
        fee = (position.entry_price + exit_price) * closed_qty * TRADE_FEE_RATE
        pnl -= fee
        pnl_percent = (pnl / cost_basis * 100) if cost_basis > 0 else 0.0
        return pnl, pnl_percent

    async def _execute_live_close(
        self, position: ActivePosition, symbol: str, exit_price: float, cost_basis: float
    ) -> Optional[tuple[float, float, float]]:
        """Execute a live close via TWAP or market order. Returns final (exit_price, pnl, pnl_percent) or None."""
        try:
            close_side = "sell" if position.side == "BUY" else "buy"
            close_value = exit_price * position.quantity
            if close_value >= self._compute_portfolio_value() * TWAP_THRESHOLD_PCT:
                result = await self._execute_twap_close(position, symbol, exit_price, close_side)
            else:
                result = await self._execute_market_close(position, symbol, exit_price, close_side)
            if result is None:
                return None
            exit_price, closed_qty = result

            pnl, pnl_percent = self._compute_live_close_pnl(position, exit_price, closed_qty, cost_basis)
            logger.info("Live close filled: %s %s qty=%.6f @ %.4f | PnL=%.2f",
                        close_side, symbol, closed_qty, exit_price, pnl)

            remaining_qty = round(position.quantity - closed_qty, 10)
            if remaining_qty * exit_price >= MIN_NOTIONAL_USD:     # less than that cannot be sold: rounding dust
                position.quantity = remaining_qty
                logger.warning("Partial fill %s: %.6f closed, %.6f remaining — position stays active",
                               symbol, closed_qty, remaining_qty)
                await self._sync_partial_fill_qty(position)
                return None
            self.active_positions.pop(symbol)
            return exit_price, pnl, pnl_percent
        except Exception:
            logger.exception("Live close order failed for %s — position remains active", symbol)
            return None

    def _update_close_metrics(self, position: ActivePosition, pnl: float, pnl_percent: float):
        self.total_realized_pnl += pnl
        for strategy_name in position.strategy.split(" + "):
            self.performance_tracker.record_trade_outcome(
                strategy_name=strategy_name.strip(), pnl_percent=round(pnl_percent, 4))

    async def _persist_closed_trade(
        self, position: ActivePosition, symbol: str, exit_price: float,
        pnl: float, pnl_percent: float, reason: str
    ):
        async with AsyncSessionLocal() as session:
            await session.execute(
                update(TradeRecord)
                .where(TradeRecord.id == position.trade_id)
                .values(
                    exit_price=exit_price,
                    profit_loss=round(pnl, 4),
                    profit_loss_percent=round(pnl_percent, 4),
                    status="closed",
                    closed_at=datetime.now(timezone.utc),
                    exit_reason=reason,
                )
            )
            if self.paper_trading:
                await session.execute(
                    update(BotSettings)
                    .where(BotSettings.id == 1)
                    .values(paper_balance=round(self.paper_balance, 8))
                )
            await session.commit()
        logger.info("Closed %s %s at %.4f | PnL: %.2f (%.2f%%) | Reason: %s | Trailing: %s",
                    position.side, symbol, exit_price, pnl, pnl_percent, reason, position.trailing_stop_activated)

    async def _close_position(self, symbol: str, exit_price: float, reason: str):
        position = self.active_positions.get(symbol)
        if position is None or symbol in self._closing:
            return
        # A real sell order takes time: a second request must not sell the same coins again
        self._closing.add(symbol)
        try:
            await self._close_open_position(position, symbol, exit_price, reason)
        finally:
            self._closing.discard(symbol)

    async def _close_open_position(self, position: ActivePosition, symbol: str, exit_price: float, reason: str):
        pnl, fee, pnl_percent, cost_basis = self._calculate_close_pnl(position, exit_price)

        if self.paper_trading:
            self._apply_paper_close(position, exit_price, fee, pnl)
        elif self.exchange is not None:
            live_result = await self._execute_live_close(position, symbol, exit_price, cost_basis)
            if live_result is None:
                return
            exit_price, pnl, pnl_percent = live_result
        else:
            self.active_positions.pop(symbol)

        self._update_close_metrics(position, pnl, pnl_percent)
        await self._persist_closed_trade(position, symbol, exit_price, pnl, pnl_percent, reason)

        await self._broadcast("trade_closed", {
            "symbol": symbol, "exit_price": exit_price,
            "pnl": round(pnl, 4), "pnl_percent": round(pnl_percent, 4),
            "reason": reason,
        })

    async def _run_trend_cycle(self):
        """Trades the active strategies on closed candles only, so decisions change at
        most once per day. As soon as a portfolio strategy is active, all active
        strategies are blended into one set of target weights; otherwise BTC+ETH
        Trend manages its own two positions."""
        members = self._portfolio_members(STRATEGY_REGISTRY)
        if members:
            await self._run_portfolio_cycle(members)
            return
        stop_updates: list[tuple[int, float]] = []
        for key, label in STRATEGY_LABELS.items():
            strategy = STRATEGY_REGISTRY.get(key)
            if key not in self.active_strategy_names or strategy is None or not strategy.enabled:
                continue
            await self._run_position_strategy(strategy, label, stop_updates)
        if stop_updates:
            await self._persist_stop_updates(stop_updates)

    async def _run_position_strategy(self, strategy, label: str,
                                     stop_updates: list[tuple[int, float]]):
        allowed = getattr(strategy, "symbols", None)
        candidates = [s for s in self.active_symbols if allowed is None or s in allowed]
        symbols = list(dict.fromkeys(
            candidates + [s for s, p in self.active_positions.items() if p.strategy == label]))
        frames = await asyncio.gather(
            *[self._fetch_ohlcv(sym, strategy.timeframe) for sym in symbols], return_exceptions=True)
        for symbol, raw in zip(symbols, frames):
            if raw is None or isinstance(raw, Exception):
                continue
            df = strategy.drop_unclosed_candle(raw, strategy.timeframe_seconds)
            position = self.active_positions.get(symbol)
            if position is not None and position.strategy == label:
                await self._manage_trend_position(strategy, position, df, stop_updates)
            elif position is None and symbol in self.active_symbols:
                await self._open_trend_position(strategy, symbol, df)

    async def _manage_trend_position(self, strategy, position: ActivePosition, df: pd.DataFrame,
                                     stop_updates: list[tuple[int, float]]):
        new_stop, exit_now = strategy.manage_position(
            df, position.entry_price, position.opened_at, position.stop_loss)
        if new_stop > position.stop_loss:
            position.stop_loss = new_stop
            position.trailing_stop_activated = new_stop > position.initial_stop_loss
            if position.trade_id:
                stop_updates.append((position.trade_id, new_stop))
        if exit_now:
            price = self.market_prices.get(position.symbol, position.current_price)
            await self._close_position(position.symbol, price, "trend_exit")

    async def _open_trend_position(self, strategy, symbol: str, df: pd.DataFrame):
        signal = strategy.compute_signal(symbol, df)
        if signal is None:
            return
        self.total_signals_today += 1
        logger.info("%s signal BUY %s @ %.6f stop=%.6f (%s)",
                    strategy.name, symbol, signal.price, signal.suggested_stop_loss, strategy.timeframe)
        await self._execute_entry_signal(EntrySignal(
            symbol=symbol, direction="BUY", composite_confidence=signal.strength,
            agreeing_strategies=[strategy.name], disagreeing_strategies=[],
            weighted_entry_price=signal.price,
            suggested_stop_loss=signal.suggested_stop_loss,
            suggested_take_profit=signal.suggested_take_profit,
            raw_signals=[signal],
        ))

    def _compute_portfolio_value(self) -> float:
        position_value = 0.0
        for pos in self.active_positions.values():
            if pos.side == "BUY":
                # Long: asset is worth current market price
                position_value += pos.current_price * pos.quantity
            else:
                # Short: margin (entry_price*qty) locked, plus unrealized PnL
                position_value += pos.entry_price * pos.quantity + pos.unrealized_pnl
        return self._available_cash() + position_value

    def _available_cash(self) -> float:
        return self.paper_balance if self.paper_trading else self._cached_live_balance

    async def _refresh_live_balance(self):
        """Fetch real USDT free balance from exchange for accurate live portfolio valuation."""
        try:
            account = await self.exchange.fetch_balance()
            usdt_free = account.get("USDT", {}).get("free")
            # Bug #4: accept 0.0 (fully invested) — only skip None/missing values
            if usdt_free is not None:
                self._cached_live_balance = float(usdt_free)
        except Exception as exc:
            logger.warning("Failed to refresh live balance: %s", exc)

    async def _broadcast_portfolio_update(self):
        portfolio_value = self._compute_portfolio_value()
        await self._broadcast("price_update", {
            "prices": self.market_prices,
            "portfolio_value": portfolio_value,
            "available_balance": self._available_cash(),
            "unrealized_pnl": sum(p.unrealized_pnl for p in self.active_positions.values()),
            "active_positions_count": len(self.active_positions),
        })

    async def _maybe_refresh_live_balance(self):
        if not self.paper_trading and self.exchange is not None:
            await self._refresh_live_balance()

    async def _trading_loop(self):
        logger.info("Trading loop started [%ds interval]", LOOP_INTERVAL_SECONDS)
        while self.is_running:
            try:
                self.last_tick = datetime.now(timezone.utc)
                if self.last_tick.date() != self._counter_day:
                    self._counter_day = self.last_tick.date()
                    self.total_trades_today = self.total_signals_today = 0
                await self._maybe_refresh_live_balance()
                await self._run_trend_cycle()
                await self._check_exit_conditions()
                await self._broadcast_portfolio_update()
                await asyncio.sleep(LOOP_INTERVAL_SECONDS)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Trading loop error")
                await asyncio.sleep(5)
        logger.info("Trading loop stopped")

    async def start(self, settings: dict) -> bool:
        """Returns False if the bot was already running."""
        async with self._lifecycle_lock:
            if self.is_running:
                return False
            await self._start(settings)
            return True

    async def _start(self, settings: dict):
        # Clear all in-memory state from any previous run to prevent stale data
        self.active_positions.clear()
        self.recent_signals.clear()
        self.total_signals_today = 0
        self.total_trades_today = 0
        self.total_realized_pnl = 0.0
        self.paper_trading = settings.get("paper_trading_enabled", True)
        self.paper_balance = settings.get("paper_balance", 10000.0)
        # Bug #5: restore all-time realized PnL from DB so dashboard doesn't wipe on restart
        try:
            from sqlalchemy import func as _sa_func
            async with AsyncSessionLocal() as _pnl_s:
                _r = await _pnl_s.execute(
                    select(_sa_func.sum(TradeRecord.profit_loss)).where(
                        TradeRecord.status == "closed",
                        TradeRecord.is_paper_trade == self.paper_trading,
                    )
                )
                self.total_realized_pnl = float(_r.scalar() or 0.0)
                logger.info("Restored all-time realized PnL: %.2f", self.total_realized_pnl)
        except Exception as _exc:
            logger.warning("Could not restore realized PnL on start: %s", _exc)
        # Reload any open positions left from a previous session (crash/restart recovery)
        try:
            async with AsyncSessionLocal() as _s:
                # Bug #3: filter by is_paper_trade to prevent paper positions
                # from loading into a live session and triggering real orders
                _r = await _s.execute(
                    select(TradeRecord).where(
                        TradeRecord.status == "open",
                        TradeRecord.is_paper_trade == self.paper_trading,
                    )
                )
                for _t in _r.scalars().all():
                    _pos = ActivePosition(
                        trade_id=_t.id, symbol=_t.symbol, side=_t.side,
                        strategy=_t.strategy, entry_price=_t.entry_price,
                        quantity=_t.quantity, stop_loss=_t.stop_loss_price,
                        take_profit=_t.take_profit_price,
                    )
                    # Keep the real entry time: the trend trail measures the
                    # highest close since entry, which a restart must not reset
                    if _t.opened_at is not None:
                        _pos.opened_at = (_t.opened_at if _t.opened_at.tzinfo
                                          else _t.opened_at.replace(tzinfo=timezone.utc))
                    self.active_positions[_t.symbol] = _pos
            if self.active_positions:
                logger.info("Reloaded %d open position(s) from previous session", len(self.active_positions))
        except Exception as _exc:
            logger.warning("Could not reload open positions on start: %s", _exc)
        self.active_symbols = settings.get("active_symbols", [BTC_USDT])
        self.active_strategy_names = [s for s in settings.get("active_strategies", ["btc_trend"])
                                      if s in STRATEGY_REGISTRY]
        # market_prices is kept current by the background _live_price_refresh_loop in main.py
        self.ohlcv_cache.clear()
        self._init_portfolio_state()
        self.risk_manager = RiskManager(
            max_portfolio_risk_percent=settings.get("max_portfolio_risk_percent", 2.0),
            max_drawdown_percent=settings.get("max_drawdown_percent", 10.0),
            max_concurrent_positions=settings.get("max_concurrent_positions", 5),
        )
        self.is_running = True
        self.start_time = time.time()
        self._main_loop_task = asyncio.create_task(self._trading_loop())
        logger.info("Engine started [paper=%s | symbols=%s | strategies=%s]",
                    self.paper_trading, self.active_symbols, self.active_strategy_names)

    async def _cancel_engine_tasks(self):
        if self._portfolio_task:
            self._portfolio_task.cancel()
            self._portfolio_task = None
        if self._main_loop_task:
            self._main_loop_task.cancel()
            try:
                await self._main_loop_task
            except asyncio.CancelledError:
                pass

    async def _close_live_position_on_stop(self, pos: ActivePosition, exchange_closed: set[str]):
        try:
            side = "sell" if pos.side == "BUY" else "buy"
            close_price = self.market_prices.get(pos.symbol, pos.entry_price)
            close_value = pos.quantity * close_price
            if close_value >= self._compute_portfolio_value() * TWAP_THRESHOLD_PCT:
                twap = self.twap_executor.create_order(
                    pos.symbol, side, pos.quantity,
                    exchange=self.exchange, price=close_price
                )
                twap = await self.twap_executor.execute_order(
                    twap, self._fetch_current_price, exchange=self.exchange
                )
                fill_price = twap.avg_fill_price or self.market_prices.get(pos.symbol, pos.current_price)
                sold = twap.total_filled
            else:
                order = await self.exchange.create_market_order(pos.symbol, side, pos.quantity)
                fill_price = float(order.get("average") or order.get("price")
                                or self.market_prices.get(pos.symbol, pos.current_price))
                sold = order.get("filled")
            unsold = 0.0 if sold is None else pos.quantity - float(sold)
            if unsold * fill_price >= MIN_NOTIONAL_USD:
                pos.quantity = unsold
                await self._sync_partial_fill_qty(pos)
                logger.error("Stop: %s only partly sold, %.6f left open in DB", pos.symbol, unsold)
                return
            self.market_prices[pos.symbol] = fill_price
            exchange_closed.add(pos.symbol)
            logger.info("Stop: live close filled: %s %s @ %.4f", side, pos.symbol, fill_price)
        except Exception:
            logger.exception("Stop: failed to close live position %s — left open in DB", pos.symbol)

    async def _close_all_positions_on_stop(self) -> set[str]:
        exchange_closed: set[str] = set()
        if not self.paper_trading and self.exchange is not None:
            for pos in tuple(self.active_positions.values()):
                await self._close_live_position_on_stop(pos, exchange_closed)
        return exchange_closed

    def _compute_stop_position_pnl(self, pos: ActivePosition, exit_px: float) -> tuple[float, float, float]:
        if pos.side == "BUY":
            pnl = (exit_px - pos.entry_price) * pos.quantity
        else:
            pnl = (pos.entry_price - exit_px) * pos.quantity
        fee = (pos.entry_price + exit_px) * pos.quantity * TRADE_FEE_RATE
        pnl -= fee
        cost = pos.entry_price * pos.quantity
        pnl_pct = (pnl / cost * 100) if cost > 0 else 0.0
        return pnl, pnl_pct, fee

    def _refund_paper_balance_for_stop(self, pos: ActivePosition, exit_px: float, fee: float, pnl: float):
        if pos.side == "BUY":
            self.paper_balance += exit_px * pos.quantity - fee
        else:
            self.paper_balance += (pos.entry_price * pos.quantity) + pnl

    async def _persist_stopped_positions(self, exchange_closed: set[str]):
        try:
            async with AsyncSessionLocal() as session:
                for pos in self.active_positions.values():
                    if not self.paper_trading and pos.symbol not in exchange_closed:
                        continue
                    exit_px = self.market_prices.get(pos.symbol, pos.current_price)
                    pnl, pnl_pct, fee = self._compute_stop_position_pnl(pos, exit_px)
                    if self.paper_trading:
                        self._refund_paper_balance_for_stop(pos, exit_px, fee, pnl)
                    await session.execute(
                        update(TradeRecord)
                        .where(TradeRecord.id == pos.trade_id)
                        .values(
                            exit_price=round(exit_px, 8),
                            profit_loss=round(pnl, 4),
                            profit_loss_percent=round(pnl_pct, 4),
                            status="closed",
                            closed_at=datetime.now(timezone.utc),
                            exit_reason="bot_stopped",
                        )
                    )
                if self.paper_trading:
                    await session.execute(
                        update(BotSettings)
                        .where(BotSettings.id == 1)
                        .values(paper_balance=round(self.paper_balance, 8))
                    )
                await session.commit()
            logger.info("Closed %d open position(s) on engine stop", len(self.active_positions))
        except Exception:
            logger.exception("Failed to close open positions on stop")

    async def _cleanup_exchanges(self):
        if self.exchange:
            await self.exchange.close()
        if self._public_data_exchange is not None:
            try:
                await self._public_data_exchange.close()
            except Exception:
                pass
            self._public_data_exchange = None

    async def stop(self, close_positions: bool = True):
        """Stop trading. With close_positions=False (a restart), open positions stay in the
        database and are loaded again by the next start."""
        async with self._lifecycle_lock:
            await self._stop(close_positions)

    async def _stop(self, close_positions: bool):
        was_running, self.is_running = self.is_running, False
        await self._cancel_engine_tasks()
        if was_running and not close_positions:
            await self._save_paper_balance()
            logger.info("Keeping %d open position(s) for the next start", len(self.active_positions))
            self.active_positions.clear()
        elif self.active_positions:
            exchange_closed = await self._close_all_positions_on_stop()
            await self._persist_stopped_positions(exchange_closed)
            self.active_positions.clear()
        self.recent_signals.clear()
        await self._cleanup_exchanges()
        logger.info("Trading engine stopped")

    def apply_settings(self, settings: dict) -> dict:
        """Hot-reload settings that are safe to change while the bot is running.
        Returns a dict indicating which settings were applied and which need a restart."""
        applied = []
        needs_restart = []

        # --- Safe to hot-reload: risk parameters ---
        new_risk_pct = settings.get("max_portfolio_risk_percent", self.risk_manager.max_portfolio_risk_percent)
        new_dd_pct = settings.get("max_drawdown_percent", self.risk_manager.max_drawdown_percent)
        new_max_pos = settings.get("max_concurrent_positions", self.risk_manager.max_concurrent_positions)
        if (new_risk_pct != self.risk_manager.max_portfolio_risk_percent
                or new_dd_pct != self.risk_manager.max_drawdown_percent
                or new_max_pos != self.risk_manager.max_concurrent_positions):
            self.risk_manager.max_portfolio_risk_percent = new_risk_pct
            self.risk_manager.max_drawdown_percent = new_dd_pct
            self.risk_manager.max_concurrent_positions = new_max_pos
            applied.append("risk_parameters")

        # --- Safe to hot-reload: active strategies ---
        new_strategies = [s for s in settings.get("active_strategies", self.active_strategy_names)
                          if s in STRATEGY_REGISTRY]
        if set(new_strategies) != set(self.active_strategy_names):
            self.active_strategy_names = new_strategies
            applied.append("active_strategies")

        # --- Safe to hot-reload: active symbols (only add new ones; keep existing positions) ---
        new_symbols = settings.get("active_symbols", self.active_symbols)
        if set(new_symbols) != set(self.active_symbols):
            # Bug #4: clear OHLCV cache for removed symbols so _fetch_current_price
            # falls back to live fetch_ticker instead of returning stale cached price
            removed = set(self.active_symbols) - set(new_symbols)
            for sym in removed:
                for cache_key in [k for k in self.ohlcv_cache if k.startswith(f"{sym}_")]:
                    self.ohlcv_cache.pop(cache_key, None)
                    self._ohlcv_cache_time.pop(cache_key, None)
            self.active_symbols = new_symbols
            applied.append("active_symbols")

        # --- NOT safe while running: mode changes ---
        if settings.get("paper_trading_enabled", self.paper_trading) != self.paper_trading:
            needs_restart.append("paper_trading_enabled")

        if applied:
            logger.info("Hot-reloaded settings: %s", ", ".join(applied))

        return {"applied": applied, "needs_restart": needs_restart}

    def get_status(self) -> dict:
        return {
            "is_running": self.is_running,
            "paper_trading": self.paper_trading,
            "active_positions": len(self.active_positions),
            "total_signals_today": self.total_signals_today,
            "trades_today": self.total_trades_today,
            "uptime_seconds": time.time() - self.start_time if self.is_running else 0,
            "last_tick": self.last_tick.isoformat() if self.last_tick else None,
            "circuit_breaker_active": self.risk_manager.circuit_breaker_active if self.risk_manager else False,
        }

    def get_portfolio_stats(self) -> dict:
        portfolio_value = self._compute_portfolio_value()
        unrealized_pnl = sum(p.unrealized_pnl for p in self.active_positions.values())
        drawdown = self.risk_manager.compute_current_drawdown_percent(portfolio_value)
        return {
            "total_balance": round(portfolio_value, 2),
            "available_balance": round(self._available_cash(), 2),
            "total_equity": round(portfolio_value, 2),
            "unrealized_pnl": round(unrealized_pnl, 2),
            "realized_pnl": round(self.total_realized_pnl, 2),
            "current_drawdown": round(drawdown, 2),
        }

    def get_performance_summary(self) -> list[dict]:
        return self.performance_tracker.get_summary()

    def get_active_positions(self) -> list[dict]:
        result = []
        for symbol, pos in self.active_positions.items():
            result.append({
                "symbol": symbol,
                "side": pos.side,
                "strategy": pos.strategy,
                "entry_price": pos.entry_price,
                "current_price": pos.current_price,
                "quantity": pos.quantity,
                "unrealized_pnl": round(pos.unrealized_pnl, 4),
                "unrealized_pnl_percent": round(pos.unrealized_pnl_percent, 2),
                "stop_loss_price": pos.stop_loss,
                "take_profit_price": pos.take_profit,
                "trailing_stop_activated": pos.trailing_stop_activated,
                "opened_at": pos.opened_at.isoformat(),
                "trade_id": pos.trade_id,
            })
        return result

    async def close_position_by_symbol(self, symbol: str, reason: str = "manual_close"):
        """Manually close a position at current market price"""
        position = self.active_positions.get(symbol)
        if position is None:
            logger.warning("Cannot close position %s - not found in active positions", symbol)
            return
        exit_price = self.market_prices.get(symbol, position.current_price)
        await self._close_position(symbol, exit_price, reason)
        logger.info("Manually closed position %s at $%.4f (reason: %s)", symbol, exit_price, reason)


trading_engine = TradingEngine()
