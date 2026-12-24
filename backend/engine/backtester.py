"""
The Backtesting Lab: the strategies of the running bot on old prices.

Every test uses the day-by-day simulator (portfolio_backtester.py) with the bot's own trading rules, plus
fees, slippage and the drawdown limit from the settings. Prices come from Binance, and before September 2018
from Coin Metrics (early_history.py).

Mode "solo" runs the chosen strategies together as one portfolio, "compare" also each one alone. All runs
are ranked against buying Bitcoin on the first day and keeping it.
"""
import asyncio
import logging
import multiprocessing
import os
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable, Optional

import pandas as pd

from engine import candles, early_history
from engine.portfolio_backtester import FEE_RATE, SLIPPAGE_BPS, performance, simulate
from engine.strategies.portfolio_strategy import panel_from_frames
from engine.strategies.registry import STRATEGY_REGISTRY

logger = logging.getLogger(__name__)

BTC = "BTC/USDT"
COIN_CHOICE = "btc_trend"     # the one strategy that can be tested on Bitcoin or Ethereum alone
MIN_UNSEEN_DAYS = 365         # a strategy needs this many days its models cannot know to win a comparison
HOLD = "hold_btc"             # the run that buys Bitcoin on the first day and keeps it
CHART_POINTS = 500
SHOWN_TRADES = 200


@dataclass
class BacktestConfig:
    strategies: list[str]
    symbols: list[str] = field(default_factory=lambda: [BTC, "ETH/USDT"])       # only for COIN_CHOICE
    days: int = 1825
    mode: str = "solo"
    initial_balance: float = 10_000.0
    fee_rate: float = FEE_RATE
    slippage_bps: float = SLIPPAGE_BPS
    max_drawdown_percent: float = 100.0


# ── One test ────────────────────────────────────────────────────────────
def _coins(config: BacktestConfig) -> list[str]:
    """What to download. Bitcoin is always needed, to compare with holding it."""
    if any(STRATEGY_REGISTRY[key].top_n for key in config.strategies):
        return candles.UNIVERSE
    pairs = [s for key in config.strategies
             for s in (config.symbols if key == COIN_CHOICE else STRATEGY_REGISTRY[key].symbols)]
    return list(dict.fromkeys(s.split("/")[0] for s in [BTC, *pairs]))


def _weights(key: str, panel: dict, config: BacktestConfig) -> pd.DataFrame:
    close = panel["close"]
    if key == COIN_CHOICE:
        panel = {"close": close[[s for s in close if s in config.symbols]]}
    return STRATEGY_REGISTRY[key].weights_history(panel).reindex(columns=close.columns, fill_value=0.0)


def _backtest(config: BacktestConfig, update: Callable[[dict], None]) -> dict:
    """Runs a whole test and returns its period and result. `update` reports the progress."""
    update({"status": "fetching_data"})
    panel = panel_from_frames(candles.download_universe(_coins(config)))
    begin = max(panel["close"].index[-1] - pd.Timedelta(days=config.days), early_history.FIRST_PRICE)
    early = early_history.load_early_panel() if begin < early_history.BINANCE_ERA else None

    update({"status": "running"})
    weights = {}
    for done, key in enumerate(config.strategies, 1):
        weights[key] = _weights(key, panel, config)
        if early:                                         # recent years stay the same however long the test is
            weights[key] = early_history.join(_weights(key, early, config), weights[key]).fillna(0.0)
        update({"progress": round(done / (len(config.strategies) + 1), 3)})
    if early:
        panel = {name: early_history.join(early[name], panel[name]) for name in panel}

    alone = config.mode == "compare" or len(config.strategies) == 1
    runs = {key: [key] for key in config.strategies} if alone else {}
    if len(config.strategies) > 1:
        runs["combined"] = config.strategies
    judged, partly_known, unseen = _judged_runs({**runs, HOLD: []}, begin, panel["close"].index[-1])
    volume_share = early_history.MAX_VOLUME_SHARE if early else None
    results = {name: _report(config, panel, sum(weights[k] for k in keys) / len(keys), begin,
                             " + ".join(STRATEGY_REGISTRY[k].name for k in keys), unseen if name in judged else None,
                             max_drawdown_pct=config.max_drawdown_percent, max_volume_share=volume_share)
               for name, keys in runs.items()}
    # Holding has no emergency stop and no drawdown limit
    everything = pd.DataFrame({BTC: 1.0}, index=panel["close"].index)
    results[HOLD] = _report(config, panel, everything, begin, "Buy and hold BTC", unseen,
                            threshold=0.02, stop_pct=0, max_volume_share=volume_share)
    results[HOLD]["metrics"].update(win_rate=None, profit_factor=None)      # say nothing about a single trade
    return {"period": _tested_period(panel["close"].loc[begin:].index, config),
            "result": _leaderboard(results, judged, partly_known)}


def _report(config: BacktestConfig, panel: dict, weights: pd.DataFrame, begin: pd.Timestamp, label: str,
            unseen: Optional[pd.Timestamp] = None, **rules) -> dict:
    """One run of the simulator, as the page shows it."""
    run = simulate(weights, panel, begin, initial=config.initial_balance, fee_rate=config.fee_rate,
                   slippage_bps=config.slippage_bps, label=label, **rules)
    equity, trades = run.equity, run.trades
    stats = performance(equity)
    gains = sum(t["pnl"] for t in trades if t["pnl"] > 0)
    losses = -sum(t["pnl"] for t in trades if t["pnl"] < 0)
    per_coin: dict[str, dict] = {}
    for trade in trades:
        coin = per_coin.setdefault(trade["symbol"], {"coin": trade["symbol"].split("/")[0], "trades": 0, "total_pnl": 0.0})
        coin["trades"] += 1
        coin["total_pnl"] += trade["pnl"]
    metrics = {
        "final_equity": round(equity.iloc[-1], 2),
        "total_return_pct": round((equity.iloc[-1] / config.initial_balance - 1) * 100, 2),
        "sharpe_ratio": round(stats["sharpe"], 2),
        "max_drawdown_pct": round(stats["max_drawdown_pct"], 2),
        "total_trades": len(trades),
        "coins": len(per_coin),
        "win_rate": round(sum(t["pnl"] > 0 for t in trades) / len(trades) * 100, 1) if trades else None,
        "profit_factor": round(gains / losses, 2) if losses else None,
        "total_fees": round(sum(t["fees"] for t in trades), 2),
        "halted_on": str(run.halted_on.date()) if run.halted_on is not None else None,
    }
    if unseen:                                            # the part no judged model could know in advance
        known = equity[:unseen - pd.Timedelta(days=1)]
        metrics["unseen_return_pct"] = round((equity.iloc[-1] / known.iloc[-1] - 1) * 100, 2)
    shown = equity.iloc[::-max(len(equity) // CHART_POINTS, 1)][::-1]       # always with the last day
    return {
        "metrics": metrics,
        "coin_breakdown": sorted(({**c, "total_pnl": round(c["total_pnl"], 2)} for c in per_coin.values()),
                                 key=lambda c: -c["total_pnl"]),
        "equity_curve": [{"timestamp": str(day), "equity": round(value, 2)} for day, value in shown.items()],
        "trades": trades[-SHOWN_TRADES:],
    }


def _judged_runs(runs: dict[str, list[str]], begin: pd.Timestamp,
                 end: pd.Timestamp) -> tuple[set[str], set[str], Optional[pd.Timestamp]]:
    """Which runs may win a comparison, which of those have models that may know its first part,
    and from which day on no such model can. A run whose models can already know all but the last
    MIN_UNSEEN_DAYS days cannot win."""
    since = {}
    for name, keys in runs.items():
        days = [STRATEGY_REGISTRY[k].unseen_since() for k in keys]
        since[name] = max([d for d in days if d is not None and d > begin], default=None)
    judged = {n for n, d in since.items() if d is None or (end - d).days >= MIN_UNSEEN_DAYS}
    partly_known = {n for n in judged if since[n] is not None}
    return judged, partly_known, max([since[n] for n in partly_known], default=None)


def _leaderboard(results: dict[str, dict], judged: set[str], partly_known: set[str]) -> dict:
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


def _tested_period(dates: pd.DatetimeIndex, config: BacktestConfig) -> dict:
    """The dates really tested, and which of them a trained model may already know."""
    start, end = dates[0], dates[-1]
    days = (end - start).days + 1
    may_know = [{"strategy": STRATEGY_REGISTRY[key].name, "before": str(since.date())} for key in config.strategies
                if (since := STRATEGY_REGISTRY[key].unseen_since()) is not None and since > start]
    return {"start": str(start.date()), "end": str(end.date()), "days": days, "requested_days": config.days,
            "short": days < config.days - 3, "may_know": may_know,
            "unseen_since": max((m["before"] for m in may_know), default=None)}


def run_job(config: BacktestConfig, update: Callable[[dict], None]) -> None:
    try:
        update({**_backtest(config, update), "status": "completed", "progress": 1.0})
    except Exception as exc:
        logger.exception("Backtest failed")
        update({"status": "failed", "error": str(exc) or type(exc).__name__})


# ── Jobs ────────────────────────────────────────────────────────────────
FINISHED = ("completed", "failed")
# "spawn": a forked process would inherit the server's sockets and its handling of the stop signal
PROCESSES = multiprocessing.get_context("spawn")


def _job_process(sender, config: BacktestConfig) -> None:
    if hasattr(os, "nice"):
        os.nice(10)                                       # trading and the dashboard come first
    run_job(config, sender.send)


class BacktestJobManager:
    """Each test runs in a process of its own, so it cannot hold up trading, and a crash ends only that test."""
    MAX_KEPT_JOBS = 20

    def __init__(self):
        self.jobs: dict[str, dict] = {}                   # oldest first
        self._processes: set[multiprocessing.process.BaseProcess] = set()

    async def start(self, config: BacktestConfig) -> str:
        job_id = uuid.uuid4().hex[:12]
        job = self.jobs[job_id] = {
            "id": job_id, "status": "starting", "progress": 0.0, "started_at": datetime.now(timezone.utc).isoformat(),
            "config": asdict(config), "period": None, "result": None, "error": None}
        receiver, sender = PROCESSES.Pipe(duplex=False)
        process = PROCESSES.Process(target=_job_process, args=(sender, config), daemon=True)
        try:
            await asyncio.to_thread(process.start)
        except BaseException:
            del self.jobs[job_id]
            raise
        sender.close()                                    # only the process holds it now, so its end is noticed
        self._processes.add(process)
        threading.Thread(target=self._follow, args=(job, process, receiver), daemon=True).start()
        finished = [k for k, j in self.jobs.items() if j["status"] in FINISHED]
        for old in finished[:max(0, len(self.jobs) - self.MAX_KEPT_JOBS)]:
            del self.jobs[old]
        return job_id

    def _follow(self, job: dict, process, receiver) -> None:
        """Copies what the process reports into the job, until the process has ended."""
        with receiver:
            try:
                while True:
                    job.update(receiver.recv())
            except (EOFError, OSError):
                pass
        process.join()
        self._processes.discard(process)
        if job["status"] not in FINISHED:                 # killed, for example because the memory ran out
            logger.error("Backtest %s ended with code %s", job["id"], process.exitcode)
            job.update(status="failed", error="The test stopped unexpectedly. Please try again.")

    def shutdown(self) -> None:
        """End all tests at once."""
        for process in tuple(self._processes):
            process.kill()

    def active_count(self) -> int:
        return sum(job["status"] not in FINISHED for job in self.jobs.values())

    def list_jobs(self) -> list[dict]:
        """Newest first, without the large results."""
        return [{k: v for k, v in job.items() if k != "result"} for job in reversed(self.jobs.values())]


backtest_manager = BacktestJobManager()
