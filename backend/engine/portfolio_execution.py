"""
The daily round (mixin for TradingEngine): trade the account to the strategies' target weights.

Once per closed daily candle, the target weights of the active strategies are averaged and the account is
traded to that average: sells first, then buys. What to trade is decided by the simulator's `trade_mask`.
The same round also runs after a start and when the active strategies change. The emergency stop is
checked every second by the engine itself.
"""
import asyncio
import logging
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional

import ccxt
import numpy as np
import pandas as pd

from engine.portfolio_backtester import trade_mask
from engine.strategies.portfolio_strategy import PortfolioStrategy
from engine.strategies.registry import STRATEGY_REGISTRY

logger = logging.getLogger(__name__)

HISTORY_DAYS = 1000           # daily candles per coin, more than any strategy looks back
MIN_COVERAGE = 0.8            # never trade with fewer up-to-date coins than this
SETTLE_SECONDS = 20           # after midnight Binance is overloaded and some requests fail
DOWNLOAD_ATTEMPTS = 3
MAX_WAIT_SECONDS = 900        # how long to wait for the last missing coins (one may have been delisted today)
RETRY_SECONDS = 60
BTC = "BTC/USDT"


def _last_day(frame: Optional[pd.DataFrame]) -> Optional[date]:
    return frame["timestamp"].iloc[-1].date() if frame is not None and len(frame) else None


def _may_still_come(frame: Optional[pd.DataFrame], candle: date) -> bool:
    """The download failed, or the coin's newest candle is only a day behind. A coin that stopped trading
    earlier, or that the exchange does not know (an empty frame), is gone: nothing to wait for."""
    return frame is None or _last_day(frame) == candle - timedelta(days=1)


class PortfolioExecutionMixin:
    def _init_round(self) -> None:
        self._round_done: Optional[tuple] = None                    # (candle, strategies) already traded
        self._round_task: Optional[tuple[tuple, asyncio.Task]] = None
        self._round_retry_at = 0.0
        self._candles: tuple[Optional[date], dict[str, pd.DataFrame]] = (None, {})     # downloaded for this day
        self._incomplete_since: tuple[Optional[date], float] = (None, 0.0)
        self.round_problem: Optional[str] = None                    # why the round is not finished, for the dashboard
        self.portfolio_plan: dict = {}

    def repeat_round(self) -> None:
        """Trade to the targets again right away, although today's round is done."""
        self._round_done, self._round_retry_at = None, 0.0

    def _active_strategies(self) -> dict[str, PortfolioStrategy]:
        """The strategies selected in the settings and not paused."""
        return {key: s for key, s in STRATEGY_REGISTRY.items() if key in self.active_strategy_names and s.enabled}

    def _coins(self, members: dict[str, PortfolioStrategy]) -> list[str]:
        return list(dict.fromkeys(symbol for strategy in members.values() for symbol in strategy.symbols))

    def price_symbols(self) -> set[str]:
        """The coins whose live price engine/price_feed.py must keep fresh."""
        return {*self.active_positions, *self._coins(self._active_strategies())}

    async def _run_daily_round(self) -> None:
        """Called every second. Trades once per closed daily candle and set of active strategies."""
        members = self._active_strategies()
        now = datetime.now(timezone.utc)
        candle = (now - timedelta(days=1)).date()
        key = (candle, tuple(members))
        if not members:
            await self._sell_everything_unwatched()
        elif (key == self._round_done
              or self._save_failed                                              # save the earlier trades first
              or (now.hour == now.minute == 0 and now.second < SETTLE_SECONDS)):
            pass
        elif self._round_task is None:
            if time.monotonic() >= self._round_retry_at:
                # Runs beside the loop: the LLMs may take minutes and must not delay the emergency stop
                self._round_task = key, asyncio.create_task(self._compute_targets(members, candle))
        elif self._round_task[1].done():
            (started_for, task), self._round_task = self._round_task, None
            if started_for != key:
                return                                  # another day or other strategies by now: start again
            self._round_retry_at = time.monotonic() + RETRY_SECONDS         # in case something goes wrong below
            try:
                targets = task.result()
            except Exception as exc:
                self.round_problem = f"The target sizes could not be calculated ({type(exc).__name__})."
                raise
            if targets is not None and await self._trade(targets, members):
                self._round_done, self.round_problem = key, None

    async def _sell_everything_unwatched(self) -> None:
        """Every strategy is paused: no rule watches the coins any more."""
        self._round_done, self.round_problem, self.portfolio_plan = None, None, {}
        if self.active_positions and time.monotonic() >= self._round_retry_at:
            self._round_retry_at = time.monotonic() + RETRY_SECONDS
            if not await self._sell_coins(list(self.active_positions), "strategy_change"):
                self._round_retry_at = 0.0

    async def _trade(self, targets: dict[str, float], members: dict[str, PortfolioStrategy]) -> bool:
        """Get fresh prices, then trade. False if that has to be tried again."""
        coins = self._coins(members)
        # Coins that only other strategies followed have no target any more: sell them
        targets = {**{s: 0.0 for s in self.active_positions if s not in coins}, **targets}
        wanted = {s for s, weight in targets.items() if weight > 0} | set(self.active_positions)
        prices = await self._refresh_prices(wanted)
        if prices is None or not await self._refresh_real_cash():
            self.round_problem = "The exchange does not answer."
            return False
        unknown = wanted - set(prices) - set(self.active_positions)
        if unknown:
            logger.warning("No live price for %s: not buying", ", ".join(sorted(unknown)))
        finished = await self._rebalance_to({s: w for s, w in targets.items() if s not in unknown},
                                            " + ".join(strategy.name for strategy in members.values()))
        if not finished:
            self.round_problem = "Some trades did not go through."
        return finished

    async def _compute_targets(self, members: dict[str, PortfolioStrategy], candle: date) -> Optional[dict[str, float]]:
        """{coin: share of the account}, the average of the strategies. None while prices are missing."""
        coins = self._coins(members)
        frames = await self._closed_days(coins, candle)
        fresh = {s for s in coins if _last_day(frames.get(s)) == candle}
        # Bitcoin is part of every model's input, and a missing pair coin would leave its share to the other one
        needed = ({BTC} & set(coins)).union(*(s.symbols for s in members.values() if s.top_n is None))
        enough = len(fresh) >= MIN_COVERAGE * len(coins) and needed <= fresh
        late = [s for s in coins if s not in fresh and (_may_still_come(frames.get(s), candle) or s in needed)]
        if late or not enough:
            # A missing coin changes which ones count as the most traded, so other sizes would be wrong too
            if self._incomplete_since[0] != candle:
                self._incomplete_since = (candle, time.monotonic())
            if not enough or time.monotonic() - self._incomplete_since[1] < MAX_WAIT_SECONDS:
                names = [s.split("/")[0] for s in late or sorted(set(coins) - fresh)]
                logger.warning("Waiting for the %s prices of %s", candle, ", ".join(names))
                missing = ", ".join(names) if len(names) <= 5 else f"{len(names)} coins"
                self.round_problem = f"The prices of {candle} are still missing for {missing}."
                return None
        gone = [s for s in coins if s not in fresh]
        if gone:
            logger.warning("Going on without %s", ", ".join(gone))
        # A coin that stopped trading gets a target of 0. One whose download failed has none, and is left alone
        traded = {s: frame for s, frame in frames.items() if len(frame)}
        weights = [await asyncio.to_thread(strategy.target_weights, traded) for strategy in members.values()]
        blend = {s: sum(w.get(s, 0.0) for w in weights) / len(weights) for s in coins if s in frames}
        self.portfolio_plan = {
            "candle": str(candle), "coins_checked": len(fresh),
            "targets": {s: round(w, 4) for s, w in sorted(blend.items(), key=lambda kv: -kv[1]) if w > 0}}
        logger.info("Targets for %s: %.0f%% invested in %d coins", candle, 100 * sum(blend.values()),
                    len(self.portfolio_plan["targets"]))
        return blend

    async def _closed_days(self, coins: list[str], candle: date) -> dict[str, pd.DataFrame]:
        """{coin: closed daily candles up to `candle`}. Coins that failed are asked again, the others only once a day."""
        if self._candles[0] != candle:
            self._candles = (candle, {})
        frames = self._candles[1]
        for attempt in range(DOWNLOAD_ATTEMPTS):
            late = [s for s in coins if _may_still_come(frames.get(s), candle)]
            if not late:
                break
            await asyncio.sleep(3 * attempt)
            for symbol, frame in zip(late, await asyncio.gather(*[self._fetch_days(s, candle) for s in late])):
                if frame is not None:
                    frames[symbol] = frame
        return {s: frames[s] for s in coins if s in frames}

    async def _fetch_days(self, symbol: str, candle: date) -> Optional[pd.DataFrame]:
        """Real candles only: strategies never trade on made-up prices. None if the download failed, and
        empty if the exchange does not know the coin."""
        try:
            rows = await self._get_data_exchange().fetch_ohlcv(symbol, timeframe="1d", limit=HISTORY_DAYS)
        except ccxt.BadSymbol:
            rows = []
        except Exception as exc:
            logger.warning("Daily prices of %s failed: %s", symbol, exc)
            return None
        else:
            if not rows:
                return None
        frame = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], unit="ms")
        return frame[frame["timestamp"].dt.date <= candle]          # today's candle is not finished yet

    async def _rebalance_to(self, targets: dict[str, float], label: str) -> bool:
        """Sell what is too much, then buy what is missing. False if that has to be repeated."""
        value = self.portfolio_value()
        self.risk_manager.update_peak_portfolio_value(value)
        symbols = [s for s in targets if self.market_prices.get(s)]
        want = np.array([max(targets[s], 0.0) * value for s in symbols])
        have = np.array([self.active_positions[s].quantity * self.market_prices[s]
                         if s in self.active_positions else 0.0 for s in symbols])
        orders = [(s, w, h) for s, w, h, go in zip(symbols, want, have, trade_mask(want, have)) if go]
        complete = True
        for symbol, target, held in orders:
            if self._stopping or self._save_failed:
                return False
            position = self.active_positions.get(symbol)
            if position is None or target > held:
                continue
            if target > 0:
                complete &= await self._sell(symbol, "rebalance", held - target)
            else:       # its strategies gave it up, or it belonged to strategies that no longer trade
                complete &= await self._sell(symbol, "signal_exit" if position.strategy == label else "strategy_change")
        await self._refresh_real_cash()                              # the proceeds can be spent now
        if self.risk_manager.is_drawdown_circuit_breaker_triggered(value):
            logger.warning("The drawdown limit is active: nothing is bought")
            orders = []
        for symbol, target, held in orders:
            if self._stopping or self._save_failed:
                return False
            if target > held and self._may_buy(symbol):
                complete &= await self._buy(symbol, target - held, label)
        for symbol, position in self.active_positions.items():
            if targets.get(symbol, 0) > 0:
                position.strategy = label
        return await self._save(*self.active_positions.values()) and complete
