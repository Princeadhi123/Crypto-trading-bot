"""
Backtesting framework for the bot's strategy (BTC+ETH Trend).

Simulates the full portfolio lifecycle over real Binance history (and Coin
Metrics prices before it, see early_history.py) with the
SAME strategy objects and RiskManager the live engine uses:
- entries on closed candles, each strategy's own trail / trend-exit rules
- taker fees, slippage, risk-based or allocation sizing, max positions
- conservative same-candle stop/target resolution (stop assumed first)

Modes: "solo" runs the selected strategies together in one portfolio;
"compare" runs each selected strategy on its own (plus combined if several).
Both are ranked against buying Bitcoin on the first day and keeping it.

Outputs: equity curve, trade list, and a metrics report
(Sharpe, Sortino, max drawdown, profit factor, per-strategy breakdown).
"""
import asyncio
import logging
import math
import multiprocessing
import time
import uuid
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Optional

import pandas as pd

from engine import early_history
from engine.portfolio_backtester import simulate
from engine.risk_manager import RiskManager
from engine.strategies.portfolio_strategy import panel_from_frames
from engine.strategy_performance_tracker import StrategyPerformanceTracker

logger = logging.getLogger(__name__)

WINDOW_CANDLES = 1000         # lookback fed to strategies (matches live OHLCV_LIMIT)
MIN_UNSEEN_DAYS = 365         # a strategy needs this many days its models cannot know to win a comparison
HOLD = "hold_btc"             # the run that buys Bitcoin on the first day and keeps it
CANDLES_PER_YEAR = {"1m": 525600, "5m": 105120, "15m": 35040, "1h": 8760, "4h": 2190, "1d": 365}


@dataclass
class BacktestConfig:
    symbols: list[str]
    days: int = 1825
    timeframe: str = "1d"
    strategies: list[str] = field(default_factory=lambda: ["btc_trend"])
    mode: str = "solo"                # "solo" | "compare"
    initial_balance: float = 10000.0
    risk_per_trade_pct: float = 1.0   # reported only; sizing comes from RiskManager
    fee_rate: float = 0.001           # 0.1% taker per leg
    slippage_bps: float = 5.0         # 5 basis points
    max_positions: int = 5


@dataclass
class SimPosition:
    symbol: str
    side: str
    entry_price: float
    quantity: float
    stop_loss: float
    take_profit: float
    entry_index: int
    strategy: str
    initial_stop: float = 0.0

    def __post_init__(self):
        if not self.initial_stop:
            self.initial_stop = self.stop_loss


class Backtester:
    """Event-driven candle-by-candle portfolio simulator."""

    def __init__(self, strategy_registry: dict):
        self._registry = strategy_registry

    # ── Data ────────────────────────────────────────────────────────────
    @staticmethod
    def fetch_history_sync(symbol: str, timeframe: str, days: int) -> pd.DataFrame:
        import ccxt
        exchange = ccxt.binance({"enableRateLimit": True, "options": {"defaultType": "spot"}})
        since = exchange.milliseconds() - days * 24 * 60 * 60 * 1000
        rows: list = []
        while True:
            batch = exchange.fetch_ohlcv(symbol, timeframe=timeframe, since=since, limit=1000)
            if not batch:
                break
            rows.extend(batch)
            since = batch[-1][0] + 1
            if len(batch) < 1000:
                break
            time.sleep(exchange.rateLimit / 1000)
        frame = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], unit="ms")
        return frame

    # ── Exit check ──────────────────────────────────────────────────────
    @staticmethod
    def _candle_exit(position: SimPosition, high: float, low: float) -> Optional[tuple[float, str]]:
        # Conservative: stop always assumed to trigger before target within same candle
        if low <= position.stop_loss:
            return position.stop_loss, "stop_loss"
        if high >= position.take_profit:
            return position.take_profit, "take_profit"
        return None

    # ── Core simulation ─────────────────────────────────────────────────
    def run(self, config: BacktestConfig, data: dict[str, pd.DataFrame],
            strategy_names: list[str], progress_callback=None,
            risk_manager: Optional[RiskManager] = None) -> dict:
        return _BacktestRuntime(self, config, data, strategy_names, progress_callback, risk_manager).run()

    # ── Metrics ─────────────────────────────────────────────────────────
    @staticmethod
    def _profit_factor(wins: list[dict], losses: list[dict]) -> float:
        gross_profit = sum(t["pnl"] for t in wins)
        gross_loss = abs(sum(t["pnl"] for t in losses))
        if gross_loss > 0:
            return gross_profit / gross_loss
        if gross_profit > 0:
            return math.inf
        return 0.0

    @staticmethod
    def _risk_adjusted_metrics(equity_series: pd.Series, timeframe: str) -> tuple[float, float]:
        returns = equity_series.pct_change().dropna()
        periods_per_year = CANDLES_PER_YEAR.get(timeframe, 105120)
        if len(returns) <= 2 or returns.std() <= 0:
            return 0.0, 0.0
        sharpe = float(returns.mean() / returns.std() * math.sqrt(periods_per_year))
        downside = returns[returns < 0]
        sortino = 0.0
        if len(downside) > 1 and downside.std() > 0:
            sortino = float(returns.mean() / downside.std() * math.sqrt(periods_per_year))
        return sharpe, sortino

    @staticmethod
    def _trade_breakdown(trades: list[dict], field: str, split_labels: bool) -> dict[str, dict]:
        breakdown: dict[str, dict] = {}
        for trade in trades:
            labels = trade[field].split(" + ") if split_labels else [trade[field]]
            for label in labels:
                key = label.strip()
                summary = breakdown.setdefault(key, {"trades": 0, "wins": 0, "pnl": 0.0})
                summary["trades"] += 1
                summary["pnl"] += trade["pnl"]
                if trade["pnl"] > 0:
                    summary["wins"] += 1
        return breakdown

    @staticmethod
    def _coin_breakdown(trades: list[dict]) -> list[dict]:
        per_coin = Backtester._trade_breakdown(trades, "symbol", False)
        return [{"coin": symbol.split("/")[0], "trades": v["trades"], "total_pnl": round(v["pnl"], 2)}
                for symbol, v in sorted(per_coin.items(), key=lambda item: -item[1]["pnl"])]

    @staticmethod
    def _strategy_breakdown(trades: list[dict]) -> list[dict]:
        per_strategy = Backtester._trade_breakdown(trades, "strategy", True)
        return [
            {"strategy": key, "trades": value["trades"], "wins": value["wins"],
             "win_rate": round(value["wins"] / value["trades"] * 100, 1),
             "total_pnl": round(value["pnl"], 2)}
            for key, value in sorted(per_strategy.items(), key=lambda item: -item[1]["pnl"])
        ]

    def _build_report(self, config: BacktestConfig, trades: list[dict],
                      equity_curve: list[dict], strategy_names: list[str]) -> dict:
        final_equity = equity_curve[-1]["equity"] if equity_curve else config.initial_balance
        total_return_pct = (final_equity / config.initial_balance - 1) * 100

        wins = [t for t in trades if t["pnl"] > 0]
        losses = [t for t in trades if t["pnl"] <= 0]
        profit_factor = self._profit_factor(wins, losses)

        # Sharpe / Sortino on per-candle equity returns, annualized by timeframe
        equity_series = pd.Series([p["equity"] for p in equity_curve])
        sharpe, sortino = self._risk_adjusted_metrics(equity_series, config.timeframe)

        # Max drawdown
        running_peak = equity_series.cummax()
        drawdowns = (equity_series - running_peak) / running_peak
        max_drawdown_pct = float(drawdowns.min() * 100) if len(drawdowns) else 0.0

        # Per-strategy breakdown
        strategy_breakdown = self._strategy_breakdown(trades)

        total_fees = sum(t["fees"] for t in trades)
        # Thin the equity curve for the frontend chart (max ~500 points)
        stride = max(len(equity_curve) // 500, 1)
        thin_curve = equity_curve[::stride]
        if thin_curve and thin_curve[-1] is not equity_curve[-1]:
            thin_curve.append(equity_curve[-1])          # end on the last day and the final equity

        return {
            "config": {
                "symbols": config.symbols, "days": config.days, "timeframe": config.timeframe,
                "strategies": strategy_names, "mode": config.mode,
                "initial_balance": config.initial_balance,
                "risk_per_trade_pct": config.risk_per_trade_pct,
                "fee_rate": config.fee_rate, "slippage_bps": config.slippage_bps,
            },
            "metrics": {
                "final_equity": round(final_equity, 2),
                "total_return_pct": round(total_return_pct, 2),
                "total_trades": len(trades),
                "coins": len({t["symbol"] for t in trades}),
                "wins": len(wins),
                "losses": len(losses),
                "win_rate": round(len(wins) / len(trades) * 100, 1) if trades else 0,
                "profit_factor": round(profit_factor, 2) if math.isfinite(profit_factor) else None,
                "sharpe_ratio": round(sharpe, 2),
                "sortino_ratio": round(sortino, 2),
                "max_drawdown_pct": round(max_drawdown_pct, 2),
                "avg_trade_pnl": round(sum(t["pnl"] for t in trades) / len(trades), 4) if trades else 0,
                "total_fees": round(total_fees, 2),
                "avg_hold_candles": round(sum(t["held_candles"] for t in trades) / len(trades), 1) if trades else 0,
            },
            "strategy_breakdown": strategy_breakdown,
            "coin_breakdown": self._coin_breakdown(trades),
            "equity_curve": thin_curve,
            "trades": trades[-200:],  # last 200 for UI
        }


def _warmup_candles(strategies) -> int:
    """Candles the indicators need before the first trade, e.g. 200 days for a 200-day average."""
    return max([50] + [s.requires_minimum_candles() for s in strategies])


class _BacktestRuntime:
    def __init__(self, backtester: Backtester, config: BacktestConfig,
                 data: dict[str, pd.DataFrame], strategy_names: list[str],
                 progress_callback, risk_manager: Optional[RiskManager]):
        self.backtester = backtester
        self.config = config
        self.data = data
        self.strategy_names = strategy_names
        self.progress_callback = progress_callback
        self.risk_manager = risk_manager or RiskManager()
        self.performance_tracker = StrategyPerformanceTracker(rolling_window=30)
        self.balance = config.initial_balance
        self.equity_curve: list[dict] = []
        self.trades: list[dict] = []
        self.open_positions: dict[str, SimPosition] = {}
        self.slip = config.slippage_bps / 10000.0
        # Same strategy objects as the live engine, keyed by their display label
        self.strategies = {
            backtester._registry[key].name: backtester._registry[key]
            for key in strategy_names if key in backtester._registry
        }
        for strat in self.strategies.values():
            strat.reset_state()
        # Align all symbols to shortest history
        self.min_len = min(len(df) for df in data.values())
        self.start_index = _warmup_candles(self.strategies.values())
        self.total_steps = max(self.min_len - self.start_index - 1, 1)
        first = next(iter(data.values()))
        self.bar_seconds = (
            (first["timestamp"].iloc[1] - first["timestamp"].iloc[0]).total_seconds()
            if len(first) > 1 else 0.0)

    def portfolio_value(self, i: int) -> float:
        unrealized = sum(
            (float(self.data[sym]["close"].iloc[i]) - pos.entry_price) * pos.quantity
            for sym, pos in self.open_positions.items())
        return self.balance + unrealized

    def close(self, position: SimPosition, exit_price: float, reason: str, index: int, sym: str):
        exit_fill = exit_price * (1 - self.slip)
        pnl = (exit_fill - position.entry_price) * position.quantity
        fees = (position.entry_price + exit_fill) * position.quantity * self.config.fee_rate
        pnl -= fees
        self.balance += pnl
        cost = position.entry_price * position.quantity
        pnl_percent = (pnl / cost * 100) if cost > 0 else 0.0
        self.performance_tracker.record_trade_outcome(position.strategy, round(pnl_percent, 4))
        self.trades.append({
            "symbol": sym, "side": position.side, "strategy": position.strategy,
            "entry_price": round(position.entry_price, 8), "exit_price": round(exit_fill, 8),
            "quantity": round(position.quantity, 8), "pnl": round(pnl, 4),
            "fees": round(fees, 4), "exit_reason": reason,
            "held_candles": index - position.entry_index,
            "opened_at": str(self.data[sym]["timestamp"].iloc[position.entry_index]),
            "closed_at": str(self.data[sym]["timestamp"].iloc[index]),
        })

    def calculate_sizing(self, sym: str, entry_fill: float, stop: float, tp: float,
                         confidence: float, label: str, i: int):
        portfolio_value = self.portfolio_value(i)
        self.risk_manager.update_peak_portfolio_value(portfolio_value)
        return self.risk_manager.calculate_position_size(
            portfolio_value=portfolio_value, entry_price=entry_fill, stop_loss_price=stop,
            signal_confidence=confidence, open_positions_count=len(self.open_positions),
            open_symbols=list(self.open_positions.keys()), symbol=sym, side="BUY",
            kelly_fraction=self.performance_tracker.get_kelly_fraction(label), take_profit_price=tp,
            allocation_fraction=(self.strategies[label].allocation_per_symbol(self.data.keys())
                                 if hasattr(self.strategies.get(label), "allocation_per_symbol") else None),
        )

    def try_open(self, sym: str, entry: float, stop: float, tp: float, confidence: float,
                 label: str, i: int) -> Optional[SimPosition]:
        if sym in self.open_positions or len(self.open_positions) >= self.config.max_positions:
            return None
        entry_fill = entry * (1 + self.slip)
        sizing = self.calculate_sizing(sym, entry_fill, stop, tp, confidence, label, i)
        if not sizing.allowed:
            return None
        if hasattr(self.strategies.get(label), "allocation_per_symbol"):
            # Same rule as the live engine: never buy more than the free cash
            cash = self.balance - sum(p.entry_price * p.quantity for p in self.open_positions.values())
            affordable = cash * 0.99
            if affordable < 5.0:
                return None
            if sizing.position_value > affordable:
                sizing.quantity *= affordable / sizing.position_value
                sizing.position_value = affordable
        position = SimPosition(
            symbol=sym, side="BUY", entry_price=entry_fill, quantity=sizing.quantity,
            stop_loss=stop, take_profit=tp, entry_index=i, strategy=label,
        )
        self.open_positions[sym] = position
        return position

    def window(self, sym: str, i: int) -> pd.DataFrame:
        return self.data[sym].iloc[max(0, i - WINDOW_CANDLES + 1):i + 1].reset_index(drop=True)

    def manage_position(self, pos: SimPosition, i: int, sym: str):
        # Entry filled at the close of entry_index, i.e. the open of the next bar
        opened_at = self.data[sym]["timestamp"].iloc[pos.entry_index] + pd.Timedelta(seconds=self.bar_seconds)
        new_stop, exit_now = self.strategies[pos.strategy].manage_position(
            self.window(sym, i), pos.entry_price, opened_at, pos.stop_loss)
        pos.stop_loss = max(pos.stop_loss, new_stop)
        if exit_now:
            self.close(pos, float(self.data[sym]["close"].iloc[i]), "trend_exit", i, sym)
            del self.open_positions[sym]

    def close_open_positions(self, i: int):
        for sym in self.open_positions.copy():
            pos = self.open_positions[sym]
            row = self.data[sym].iloc[i]
            exit_hit = self.backtester._candle_exit(pos, float(row["high"]), float(row["low"]))
            if exit_hit:
                reason = "trailing_stop" if pos.stop_loss > pos.initial_stop else exit_hit[1]
                self.close(pos, exit_hit[0], reason, i, sym)
                del self.open_positions[sym]
            else:
                self.manage_position(pos, i, sym)

    def open_positions_for_signals(self, i: int):
        for label, strat in self.strategies.items():
            allowed = getattr(strat, "symbols", None)
            for sym in self.data:
                if sym in self.open_positions or (allowed is not None and sym not in allowed):
                    continue
                if len(self.open_positions) >= self.config.max_positions:
                    return
                window = self.window(sym, i)
                sig = strat.compute_signal(sym, window)
                if sig is None:
                    continue
                self.try_open(sym, sig.price, sig.suggested_stop_loss, sig.suggested_take_profit,
                              sig.strength, label, i)

    def record_step(self, step: int, i: int):
        self.equity_curve.append({
            "timestamp": str(self.data[next(iter(self.data))]["timestamp"].iloc[i]),
            "equity": round(self.portfolio_value(i), 2),
        })
        if self.progress_callback and step % 200 == 0:
            self.progress_callback(step / self.total_steps)
        if step % 25 == 0:
            time.sleep(0)   # yield the GIL to the API server

    def run(self) -> dict:
        for step, i in enumerate(range(self.start_index, self.min_len - 1)):
            self.close_open_positions(i)
            self.open_positions_for_signals(i)
            self.record_step(step, i)
        # Force-close leftovers at final close
        last_i = self.min_len - 2
        for sym in self.open_positions.copy():
            pos = self.open_positions[sym]
            self.close(pos, float(self.data[sym]["close"].iloc[last_i]), "end_of_backtest", last_i, sym)
            del self.open_positions[sym]
        return self.backtester._build_report(
            self.config, self.trades, self.equity_curve, self.strategy_names,
        )


# ── Worker-process entry point ───────────────────────────────────────────
# Must be a plain module-level function (not a bound method) so it can be
# pickled and sent to a fresh worker process on Windows (spawn start method).
def _fetch_job_data(config: BacktestConfig, registry: dict) -> dict[str, pd.DataFrame]:
    """The requested days, plus the warm-up before them so that trading starts on the first one."""
    warmup = _warmup_candles(registry[key] for key in config.strategies)
    data: dict[str, pd.DataFrame] = {}
    for sym in config.symbols:
        df = Backtester.fetch_history_sync(sym, config.timeframe, config.days + warmup)
        if len(df) > warmup + 2:
            data[sym] = df
    return data


def _make_job_risk_manager(config: BacktestConfig, risk_kwargs: Optional[dict]) -> RiskManager:
    # Fresh instance per run — RiskManager carries mutable state (peak value,
    # circuit breaker) that must not leak between compare mode's sub-runs.
    risk_manager = RiskManager(**(risk_kwargs or {}))
    config.max_positions = risk_manager.max_concurrent_positions
    return risk_manager


def _run_candle_job(job: Any, registry: dict, config: BacktestConfig, risk_kwargs: Optional[dict]):
    """BTC+ETH Trend alone on Binance prices: candle by candle, with the live engine's risk rules."""
    data = _fetch_job_data(config, registry)
    if not data:
        raise ValueError("No historical data fetched")
    job["status"] = "running"

    def progress(fraction: float):
        job["progress"] = round(fraction, 3)
    report = Backtester(registry).run(config, data, config.strategies, progress,
                                      risk_manager=_make_job_risk_manager(config, risk_kwargs))
    bitcoin = data.get("BTC/USDT")
    if bitcoin is None:                                   # not picked on the page, but needed for the comparison
        bitcoin = Backtester.fetch_history_sync("BTC/USDT", config.timeframe, config.days + 2)
    closed = {name: table.iloc[:-1] for name, table in panel_from_frames({"BTC/USDT": bitcoin}).items()}
    hold = _hold_bitcoin(config, closed, pd.Timestamp(report["equity_curve"][0]["timestamp"]))
    name = config.strategies[0] if len(config.strategies) == 1 else "combined"
    job["result"] = _leaderboard({name: report, HOLD: hold}, {name, HOLD})


def _run_portfolio_job(job: Any, registry: dict, config: BacktestConfig, risk_kwargs: Optional[dict]):
    """Target-weight strategies: full coin universe, one simulator shared with live trading."""
    from engine.candles import download_universe

    panel = panel_from_frames(download_universe())
    if "BTC/USDT" not in panel["close"]:
        raise ValueError("Bitcoin's prices could not be downloaded. Please try again.")
    begin = max(panel["close"].index[-1] - pd.Timedelta(days=config.days), early_history.FIRST_PRICE)
    early = early_history.load_early_panel() if begin < early_history.BINANCE_ERA else None
    volume_share = early_history.MAX_VOLUME_SHARE if early else None

    def weights_for(key: str, prices: dict) -> pd.DataFrame:
        if getattr(registry[key], "is_portfolio", False):
            return registry[key].weights_history(prices)
        close = prices["close"]                           # this one trades only the coins picked on the page
        chosen = close[[s for s in close if s in config.symbols]]
        return registry[key].weights_history({"close": chosen}).reindex(columns=close.columns, fill_value=0.0)

    job["status"] = "running"
    weights = {}
    for index, key in enumerate(config.strategies):
        weights[key] = weights_for(key, panel)
        if early:                                         # recent years stay the same however long the test is
            weights[key] = early_history.join(weights_for(key, early), weights[key]).fillna(0.0)
        job["progress"] = round((index + 1) / (len(config.strategies) + 1), 3)
    alone = config.mode == "compare" or len(config.strategies) == 1
    runs = {key: [key] for key in config.strategies} if alone else {}
    if len(config.strategies) > 1:
        runs["combined"] = config.strategies
    if early:
        panel = {name: early_history.join(early[name], panel[name]) for name in panel}
    judged, partly_known, unseen = _judged_runs({**runs, HOLD: []}, registry, begin, panel["close"].index[-1])
    whole_market = replace(config, symbols=[f"top coins of {panel['close'].shape[1]}"])
    results = {}
    for name, keys in runs.items():
        results[name] = _simulated_report(
            whole_market, panel, sum(weights[k] for k in keys) / len(keys), begin, keys,
            " + ".join(registry[k].name for k in keys), unseen if name in judged else None,
            max_drawdown_pct=(risk_kwargs or {}).get("max_drawdown_percent", 100.0), max_volume_share=volume_share)
    results[HOLD] = _hold_bitcoin(config, panel, begin, unseen, volume_share)
    job["result"] = _leaderboard(results, judged, partly_known)


def _simulated_report(config: BacktestConfig, panel: dict, weights: pd.DataFrame, begin: pd.Timestamp, keys: list[str],
                      label: str, unseen: Optional[pd.Timestamp] = None, **rules) -> dict:
    """One run of the day-by-day simulator, as a report for the page."""
    run = simulate(weights, panel, begin, initial=config.initial_balance, fee_rate=config.fee_rate,
                   slippage_bps=config.slippage_bps, label=label, **rules)
    curve = [{"timestamp": str(t), "equity": round(v, 2)} for t, v in run.equity.items()]
    report = Backtester({})._build_report(replace(config, days=len(curve)), run.trades, curve, keys)
    report["metrics"]["halted_on"] = str(run.halted_on.date()) if run.halted_on is not None else None
    if unseen:                                            # the part no judged model could know in advance
        known = run.equity[:unseen - pd.Timedelta(days=1)]
        report["metrics"]["unseen_return_pct"] = round((run.equity.iloc[-1] / known.iloc[-1] - 1) * 100, 2)
    return report


def _hold_bitcoin(config: BacktestConfig, panel: dict, begin: pd.Timestamp, unseen: Optional[pd.Timestamp] = None,
                  volume_share: Optional[float] = None) -> dict:
    """Buying Bitcoin on the first day and keeping it, after the same costs. No stop and no drawdown limit."""
    everything = pd.DataFrame({"BTC/USDT": 1.0}, index=panel["close"].index)
    report = _simulated_report(replace(config, symbols=["BTC/USDT"]), panel, everything, begin, [], "Buy and hold BTC",
                               unseen, threshold=0.02, stop_pct=0, max_volume_share=volume_share)
    report["metrics"].update(win_rate=None, profit_factor=None)      # say nothing about a single trade
    return report


def _leaderboard(results: dict[str, dict], judged: set[str], partly_known: frozenset = frozenset()) -> dict:
    """All runs, ranked by return. The `winner` can be buy and hold; `best` is the strategy to deploy.
    Runs outside `judged` cannot win, and are only deployed if there is no other strategy."""
    rows = sorted(({"name": name, **report["metrics"]} for name, report in results.items()),
                  key=lambda row: row["total_return_pct"], reverse=True)

    def top(names: set[str]) -> str:
        """The highest return. A run with a model must also be ahead in the years its models cannot know."""
        candidates = [row for row in rows if row["name"] in names]
        ahead = max(candidates, key=lambda row: row.get("unseen_return_pct", 0.0))["name"]
        return next(row["name"] for row in candidates if row["name"] not in partly_known or row["name"] == ahead)
    strategies = set(results) - {HOLD}
    return {"comparison": rows, "runs": results, "winner": top(judged), "best": top(judged & strategies or strategies)}


def _judged_runs(runs: dict[str, list[str]], registry: dict, begin: pd.Timestamp,
                 end: pd.Timestamp) -> tuple[set[str], set[str], Optional[pd.Timestamp]]:
    """Which runs may win a comparison, which of those have models that may know its first part,
    and from which day on no such model can. A run whose models can already know all but the last
    MIN_UNSEEN_DAYS days cannot win."""
    since = {}
    for name, keys in runs.items():
        days = [registry[k].unseen_since() for k in keys if hasattr(registry[k], "unseen_since")]
        since[name] = max([d for d in days if d is not None and d > begin], default=None)
    judged = {n for n, d in since.items() if d is None or (end - d).days >= MIN_UNSEEN_DAYS}
    partly_known = {n for n in judged if since[n] is not None}
    return judged, partly_known, max([since[n] for n in partly_known], default=None)


def _tested_period(result: dict, registry: dict, config: BacktestConfig) -> Optional[dict]:
    """The dates really tested, and which of them a trained model may already know."""
    report = next(iter(result["runs"].values()))
    if not report["equity_curve"]:
        return None
    start, end = (pd.Timestamp(report["equity_curve"][i]["timestamp"]).normalize() for i in (0, -1))
    days = (end - start).days + 1
    short = days < config.days - 3                        # the newest candle is not closed yet
    may_know = []
    for key in config.strategies:
        since = registry[key].unseen_since() if hasattr(registry[key], "unseen_since") else None
        if since is not None and since > start:
            may_know.append({"strategy": registry[key].name, "before": str(since.date())})
    return {"start": str(start.date()), "end": str(end.date()), "days": days, "requested_days": config.days,
            "short": short, "may_know": may_know,
            "unseen_since": max(m["before"] for m in may_know) if may_know else None}


def _execute_backtest_job(job: Any, registry: dict, config: BacktestConfig, risk_kwargs: Optional[dict]):
    """Runs an entire backtest job (data fetch + simulation) inside an isolated
    worker process so the CPU-heavy loop can't stall the API server.
    `job` is a multiprocessing.Manager dict proxy (or a plain dict in tests)."""
    try:
        job["status"] = "fetching_data"
        before_binance = pd.Timestamp.now() - pd.Timedelta(days=config.days) < early_history.BINANCE_ERA
        portfolio = any(getattr(registry[k], "is_portfolio", False) for k in config.strategies)
        run_job = _run_portfolio_job if before_binance or portfolio else _run_candle_job
        run_job(job, registry, config, risk_kwargs)
        job["period"] = _tested_period(job["result"], registry, config)
        job["status"] = "completed"
        job["progress"] = 1.0
        job["finished_at"] = datetime.now(timezone.utc).isoformat()
    except Exception as exc:
        logger.exception("Backtest job failed")
        job["status"] = "failed"
        job["error"] = str(exc)


# ── Async job manager ───────────────────────────────────────────────────
FINISHED = ("completed", "failed")
# "spawn": forked helpers would inherit the server's sockets and its handling of the stop
# signal, and kept a restart waiting for 90 seconds
PROCESSES = multiprocessing.get_context("spawn")


class BacktestJobManager:
    """Dispatches backtests to a small pool of worker processes and tracks
    progress/results via a shared multiprocessing.Manager dict per job."""

    _executor: Optional[ProcessPoolExecutor] = None
    _manager: Optional[Any] = None
    MAX_KEPT_JOBS = 20

    def __init__(self, strategy_registry: dict):
        self._registry = strategy_registry
        self.jobs: dict[str, Any] = {}   # job_id -> manager DictProxy

    @classmethod
    def _ensure_pool(cls):
        if cls._executor is None:
            cls._manager = PROCESSES.Manager()
            cls._executor = ProcessPoolExecutor(max_workers=2, mp_context=PROCESSES)

    async def start(self, config: BacktestConfig) -> str:
        self._ensure_pool()
        job_id = uuid.uuid4().hex[:12]
        job_proxy = BacktestJobManager._manager.dict({
            "id": job_id, "status": "queued", "progress": 0.0,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "config": vars(config), "period": None, "result": None, "error": None,
        })
        self.jobs[job_id] = job_proxy
        # Mirror the exact risk parameters currently configured on the Settings
        # page so the backtest's risk engine matches live/paper trading 1:1,
        # instead of relying on RiskManager's hardcoded defaults.
        risk_kwargs: dict = {}
        try:
            from models.database import AsyncSessionLocal, BotSettings
            from sqlalchemy import select as _select
            async with AsyncSessionLocal() as session:
                result = await session.execute(_select(BotSettings).where(BotSettings.id == 1))
                row = result.scalar_one_or_none()
                if row:
                    risk_kwargs = {
                        "max_portfolio_risk_percent": row.max_portfolio_risk_percent,
                        "max_drawdown_percent": row.max_drawdown_percent,
                        "max_concurrent_positions": row.max_concurrent_positions,
                    }
        except Exception as exc:
            logger.warning("Could not load live risk settings for backtest, using defaults: %s", exc)
        future = BacktestJobManager._executor.submit(
            _execute_backtest_job, job_proxy, self._registry, config, risk_kwargs)
        asyncio.wrap_future(future).add_done_callback(lambda done: self._after_job(job_proxy, done))
        self._forget_old_jobs()
        return job_id

    @classmethod
    def _after_job(cls, job, done):
        """A worker that was killed (out of memory) cannot report it, and breaks its pool."""
        if done.cancelled() or done.exception() is None:
            return
        logger.error("Backtest worker died: %s", done.exception())
        job["status"], job["error"] = "failed", "The backtest process stopped unexpectedly"
        cls._executor = ProcessPoolExecutor(max_workers=2, mp_context=PROCESSES)

    @classmethod
    def shutdown(cls):
        """End the helper processes at once, also in the middle of a backtest."""
        if cls._executor is None:
            return
        workers = list((cls._executor._processes or {}).values())
        cls._executor.shutdown(wait=False, cancel_futures=True)
        for worker in workers:
            worker.kill()
        cls._manager.shutdown()
        cls._executor = cls._manager = None

    def _forget_old_jobs(self):
        finished = [k for k, job in self.jobs.items() if job["status"] in FINISHED]      # oldest first
        for job_id in finished[:max(0, len(self.jobs) - self.MAX_KEPT_JOBS)]:
            del self.jobs[job_id]

    def active_count(self) -> int:
        return sum(job["status"] not in FINISHED for job in self.jobs.values())

    def get(self, job_id: str) -> Optional[dict]:
        proxy = self.jobs.get(job_id)
        return dict(proxy) if proxy is not None else None

    def list_jobs(self) -> list[dict]:
        plain_jobs = [dict(job) for job in self.jobs.values()]
        return [
            {k: v for k, v in job.items() if k != "result"}
            for job in sorted(plain_jobs, key=lambda j: j["started_at"], reverse=True)
        ]
