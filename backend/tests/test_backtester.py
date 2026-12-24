"""The day-by-day simulator and the Backtesting Lab."""
import asyncio
import gzip
import time

import httpx
import numpy as np
import pandas as pd
import pytest

from engine import backtester, candles, early_history
from engine.backtester import BacktestConfig, BacktestJobManager
from engine.portfolio_backtester import simulate, trade_mask
from engine.strategies import encoder_strategy, llm_strategy
from engine.strategies.donchian_strategy import DonchianEnsembleStrategy
from tests.helpers import BTC, ETH, endless_job, finishing_job


def _run(**config) -> dict:
    """A whole test, as its own process would run it."""
    job = {}
    backtester.run_job(BacktestConfig(**config), job.update)
    assert job["status"] == "completed", job.get("error")
    return job


def _history(coins, days=1500, end="2026-12-22"):
    """In place of the download: every coin rises steadily."""
    dates = pd.date_range(end=end, periods=days, freq="D")
    close = 100 * np.exp(np.linspace(0, 1, days))
    return {f"{c}/USDT": pd.DataFrame({"timestamp": dates, **dict.fromkeys(("open", "high", "low", "close"), close), "volume": 1.0})
            for c in coins}


# ── Simulator ───────────────────────────────────────────────────────────

def _flat(prices):
    frame = pd.DataFrame({"X/USDT": prices}, index=pd.date_range("2024-01-01", periods=len(prices)), dtype=float)
    return {"close": frame, "low": frame}


def test_simulator_charges_exact_costs():
    market = _flat([100, 100, 100])
    weights = pd.DataFrame({"X/USDT": [0.5, 0.5, 0.0]}, index=market["close"].index)
    run = simulate(weights, market, None, initial=10_000, fee_rate=0.001, slippage_bps=5)
    spent = 5000 / (100 * 1.0005) * 100 * 0.9995          # value after slippage in and out
    assert run.equity.iloc[-1] == pytest.approx(10_000 - 5000 * 1.001 + spent * 0.999)
    assert len(run.trades) == 1


def test_simulator_uses_next_day_return_and_trades_add_up(panel):
    market = _flat([100, 200, 200])
    late = pd.DataFrame({"X/USDT": [0.0, 0.5, 0.5]}, index=market["close"].index)
    assert simulate(late, market, None).equity.max() <= 10_000       # the day-2 jump is not earned
    run = simulate(DonchianEnsembleStrategy().weights_history(panel), panel, "2024-01-01")
    assert run.equity.iloc[-1] - 10_000 == pytest.approx(sum(t["pnl"] for t in run.trades), abs=1e-4)
    assert run.exposure.max() <= 1


def test_simulator_stop_delisting_and_circuit_breaker():
    market = _flat([100, 60, 60])
    on = pd.DataFrame({"X/USDT": [0.9, 0.0, 0.0]}, index=market["close"].index)
    assert simulate(on, market, None).trades[0]["exit_reason"] == "stop_loss"
    gone = _flat([100, 90, np.nan])
    assert simulate(on.assign(**{"X/USDT": 0.9}), gone, None).trades[-1]["exit_reason"] == "delisted"
    crash = _flat([100, 50, 100, 200])
    always = pd.DataFrame({"X/USDT": 0.9}, index=crash["close"].index)
    assert simulate(always, crash, None, max_drawdown_pct=20).equity.iloc[-1] < 10_000   # never re-enters


def test_trade_mask_ignores_small_drift():
    want, have = np.array([1000.0, 1000, 0, 500]), np.array([900.0, 700, 3, 0])
    assert trade_mask(want, have, 0.2).tolist() == [False, True, True, True]


def test_simulator_volume_limit_and_drawdown_day():
    market = _flat([100.0] * 12)
    market["quote_volume"] = pd.DataFrame(10_000.0, index=market["close"].index, columns=["X/USDT"])
    half = pd.DataFrame({"X/USDT": 0.5}, index=market["close"].index)
    run = simulate(half, market, None, max_volume_share=0.10)                  # at most $1,000 a day
    assert run.exposure.iloc[0] == pytest.approx(0.10, abs=0.001) and run.exposure.iloc[1] == pytest.approx(0.20, abs=0.001)
    assert 0.39 < run.exposure.iloc[-1] < 0.51                                 # and gets there over several days
    half.iloc[-3:] = 0.0
    sales = [t for t in simulate(half, market, None, max_volume_share=0.10).trades if t["exit_reason"] == "signal_exit"]
    assert len(sales) == 3 and all(t["quantity"] * 100 == pytest.approx(1_000) for t in sales)
    crash = _flat([100, 50, 100])
    always = pd.DataFrame({"X/USDT": 0.9}, index=crash["close"].index)
    assert simulate(always, crash, None, max_drawdown_pct=20).halted_on == crash["close"].index[1]
    assert simulate(always, crash, None).halted_on is None


# ── Backtesting Lab ─────────────────────────────────────────────────────

def test_a_model_wins_only_if_it_is_also_ahead_in_the_years_it_cannot_know():
    def board(encoder, may_win=("encoder", "donchian", "hold_btc")):
        returns = {"encoder": encoder, "donchian": (500, 20), "hold_btc": (700, 5)}
        reports = {name: {"metrics": {"total_return_pct": total, "unseen_return_pct": unseen}} for name, (total, unseen) in returns.items()}
        result = backtester._leaderboard(reports, set(may_win), {"encoder"} & set(may_win))
        return result["winner"], result["best"]
    assert board((900, 30)) == ("encoder", "encoder")
    assert board((900, 10)) == ("hold_btc", "donchian")                        # good only in years it may know
    assert board((900, 30), may_win=("donchian", "hold_btc")) == ("hold_btc", "donchian")
    assert board((400, 30)) == ("hold_btc", "donchian")


def test_backtest_marks_years_a_model_may_know_and_picks_the_winner_without_them(panel, monkeypatch):
    monkeypatch.setattr(candles, "download_universe", dict.fromkeys)
    monkeypatch.setattr(backtester, "panel_from_frames", lambda _: panel)
    last = panel["close"].index[-1]
    cutoff = last - pd.Timedelta(days=400)
    monkeypatch.setattr(llm_strategy, "MODEL_KNOWS_UNTIL", cutoff)
    monkeypatch.setattr(encoder_strategy.EncoderFilterStrategy, "unseen_since", lambda self: None)

    def run(days):
        job = _run(days=days, strategies=["donchian", "llm_overseer"], mode="compare")
        return job["period"], job["result"]
    period, result = run(600)
    assert period["days"] == 601 and not period["short"]                       # the full period, not cut short
    assert period["may_know"] == [{"strategy": "LLM Overseer", "before": str(cutoff.date())}]
    for report in result["runs"].values():
        curve = {p["timestamp"][:10]: p["equity"] for p in report["equity_curve"]}
        before = curve[str((cutoff - pd.Timedelta(days=1)).date())]
        assert report["metrics"]["unseen_return_pct"] == pytest.approx((report["metrics"]["final_equity"] / before - 1) * 100, abs=0.02)
    period, result = run(100)                                                  # all after the cutoff: nothing to mark
    assert period["may_know"] == [] and period["unseen_since"] is None
    assert "unseen_return_pct" not in result["comparison"][0] and result["winner"] == result["comparison"][0]["name"]
    # The models may know nearly everything: the LLM cannot win, and the rest is compared over the whole period
    monkeypatch.setattr(llm_strategy, "MODEL_KNOWS_UNTIL", last - pd.Timedelta(days=60))
    period, result = run(500)
    assert result["best"] == "donchian" and period["may_know"]
    assert not any("unseen_return_pct" in row for row in result["comparison"])


def test_buy_and_hold_is_ranked_and_can_win_but_is_never_the_strategy_to_deploy(panel, monkeypatch):
    close = panel["close"].copy()
    monkeypatch.setattr(candles, "download_universe", dict.fromkeys)
    monkeypatch.setattr(backtester, "panel_from_frames",
                        lambda _: {**{f: close for f in ("open", "high", "low", "close")}, "quote_volume": panel["quote_volume"]})

    def run(growth, strategies, mode="compare"):
        close["BTC/USDT"] = 100 * np.exp(growth * np.arange(len(close)))
        return _run(days=300, strategies=strategies, mode=mode, max_drawdown_percent=20.0)["result"]
    result = run(0.02, ["btc_trend", "donchian"])
    hold = result["runs"]["hold_btc"]["metrics"]
    assert hold["total_return_pct"] == pytest.approx((np.exp(6) * 0.997 - 1) * 100, rel=0.001)         # both trades cost 0.15%
    assert hold["total_trades"] == 1 and hold["win_rate"] is None
    assert [row["name"] for row in result["comparison"]][0] == result["winner"] == "hold_btc"
    assert result["best"] in ("btc_trend", "donchian", "combined")
    result = run(-0.01, ["btc_trend", "donchian"], mode="solo")
    assert set(result["runs"]) == {"combined", "hold_btc"} and result["winner"] == result["best"] == "combined"
    assert result["runs"]["hold_btc"]["metrics"]["max_drawdown_pct"] == pytest.approx((np.exp(-3) - 1) * 100, abs=0.1)
    assert result["runs"]["hold_btc"]["metrics"]["halted_on"] is None                                   # it has no drawdown limit
    result = run(-0.01, ["llm_overseer"])                                                               # may know these years
    assert result["winner"] == "hold_btc" and result["best"] == "llm_overseer"


def test_backtest_before_binance_joins_both_price_sources(monkeypatch):
    era, last = early_history.BINANCE_ERA, pd.Timestamp.now().normalize() - pd.Timedelta(days=1)

    def prices(start, end, coins):
        days = pd.date_range(start, end, freq="D")
        growth = (days - early_history.FIRST_PRICE).days.to_numpy() * 0.001
        close = pd.DataFrame({c: np.exp(growth) for c in coins}, index=days)
        return {**{f: close for f in ("open", "high", "low", "close")}, "quote_volume": close * 0 + 1e9}
    recent = prices("2017-08-17", last, ["BTC/USDT", "ETH/USDT", "ADA/USDT"])
    old = prices(early_history.FIRST_PRICE, era - pd.Timedelta(days=1), ["BTC/USDT", "ETH/USDT", "MAID/USDT"])
    old["close"].loc[:"2015-08-07", "ETH/USDT"] = np.nan                       # Ethereum did not exist yet
    monkeypatch.setattr(candles, "download_universe", dict.fromkeys)
    monkeypatch.setattr(backtester, "panel_from_frames", lambda _: recent)
    monkeypatch.setattr(early_history, "load_early_panel", lambda: old)

    def run(symbols, days=8000, strategies=("btc_trend",)):
        return _run(symbols=symbols, days=days, strategies=list(strategies))
    job = run(["BTC/USDT", "ETH/USDT"])
    assert job["period"]["start"] == "2010-07-18" and job["period"]["end"] == str(last.date()) and job["period"]["short"]
    report, hold = job["result"]["runs"]["btc_trend"], job["result"]["runs"]["hold_btc"]
    trades = report["trades"]
    assert min(t["opened_at"] for t in trades if t["symbol"] == "BTC/USDT")[:10] == "2011-02-02"    # after 200 days
    assert min(t["opened_at"] for t in trades if t["symbol"] == "ETH/USDT")[:10] > "2015-08-08"
    assert {c["coin"] for c in report["coin_breakdown"]} == {"BTC", "ETH"} and report["metrics"]["coins"] == 2
    assert hold["metrics"]["total_return_pct"] > report["metrics"]["total_return_pct"] > 0
    assert {c["coin"] for c in run(["BTC/USDT"])["result"]["runs"]["btc_trend"]["coin_breakdown"]} == {"BTC"}
    # A coin that only the old source knows is sold when that source ends
    trades = run(["BTC/USDT"], strategies=("donchian",))["result"]["runs"]["donchian"]["trades"]
    sold = [t for t in trades if t["symbol"] == "MAID/USDT"]
    assert all(t["closed_at"][:10] <= str(era.date()) for t in sold)


def test_early_prices_keep_the_shape_of_the_binance_panel(tmp_path, monkeypatch):
    cache = tmp_path / "early.csv.gz"
    cache.write_bytes(gzip.compress(b"day,coin,close,quote_volume\n2010-07-18,BTC,0.08,\n2010-07-19,BTC,0.10,50\n2010-07-20,BTC,0.05,60\n"))
    monkeypatch.setattr(early_history, "CACHE_FILE", cache)
    panel = early_history.load_early_panel()
    assert set(panel) == {"open", "high", "low", "close", "quote_volume"} and list(panel["close"]) == ["BTC/USDT"]
    assert panel["close"].index[-1] == early_history.BINANCE_ERA - pd.Timedelta(days=1)
    row = {k: v["BTC/USDT"].iloc[2] for k, v in panel.items()}
    assert row == {"open": 0.10, "high": 0.10, "low": 0.05, "close": 0.05, "quote_volume": 60}
    joined = early_history.join(panel["close"], pd.DataFrame({"ADA/USDT": 1.0}, index=pd.date_range("2018-08-01", "2018-09-03")))
    assert joined.index.is_unique and joined.index.is_monotonic_increasing
    assert joined["ADA/USDT"].first_valid_index() == early_history.BINANCE_ERA


def test_a_test_covers_the_requested_days_and_can_buy_on_the_first_one(monkeypatch):
    """The 200-day average is ready before the first day."""
    monkeypatch.setattr(candles, "download_universe", _history)
    for days in (30, 1000):
        job = _run(strategies=["btc_trend"], days=days)
        period, runs = job["period"], job["result"]["runs"]
        assert period["days"] == days + 1 and not period["short"] and period["end"] == "2026-12-22"
        assert runs["btc_trend"]["trades"][0]["opened_at"][:10] == period["start"]
        for run in runs.values():                                               # buy and hold: the same days
            shown = [point["timestamp"][:10] for point in run["equity_curve"]]
            assert shown[-1] == period["end"] and shown[0][:7] == period["start"][:7]
            assert len(shown) <= 2 * backtester.CHART_POINTS


def test_only_the_needed_coins_are_downloaded_and_bitcoin_always(monkeypatch):
    asked = []
    monkeypatch.setattr(candles, "download_universe", lambda coins: asked.append(list(coins)) or _history(coins))
    job = _run(strategies=["btc_trend"], symbols=[ETH], days=30)
    assert asked == [["BTC", "ETH"]]
    assert [c["coin"] for c in job["result"]["runs"]["btc_trend"]["coin_breakdown"]] == ["ETH"]
    _run(strategies=["trend_mix"], symbols=[ETH], days=30)                      # the choice is only for BTC+ETH Trend
    _run(strategies=["btc_trend", "donchian"], symbols=[BTC], days=30)
    assert asked[1:] == [["BTC", "ETH"], candles.UNIVERSE]


def test_a_failed_download_ends_the_test_and_names_the_coin(monkeypatch):
    monkeypatch.setattr(candles.time, "sleep", lambda _s: None)

    def download(coin):
        if coin == "DEAD":
            raise httpx.HTTPStatusError("gone", request=None, response=httpx.Response(400))
        if coin in broken:
            raise httpx.ConnectError("no answer")
        return _history([coin])[f"{coin}/USDT"]
    monkeypatch.setattr(candles, "download_daily", download)
    broken = set()
    assert list(candles.download_universe(["BTC", "DEAD", "ETH"])) == [BTC, ETH]        # Binance removed it: go on
    broken = {"ETH"}
    job = {}
    backtester.run_job(BacktestConfig(strategies=["btc_trend"]), job.update)
    assert job["status"] == "failed" and "ETH" in job["error"] and "BTC" not in job["error"]


async def _wait(condition, seconds=30):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "waited too long"
        await asyncio.sleep(0.05)


def test_a_killed_test_is_reported_and_leaves_the_others_alone(monkeypatch):
    async def scenario():
        manager = BacktestJobManager()
        monkeypatch.setattr(backtester, "_job_process", endless_job)
        lost = await manager.start(BacktestConfig(strategies=["btc_trend"]))
        monkeypatch.setattr(backtester, "_job_process", finishing_job)
        await _wait(lambda: manager.jobs[lost]["status"] == "running")
        assert manager.active_count() == 1
        good = await manager.start(BacktestConfig(strategies=["btc_trend"], days=77))
        await _wait(lambda: manager.jobs[good]["status"] == "completed")
        assert manager.jobs[good]["result"] == {"days": 77} and manager.jobs[lost]["status"] == "running"
        manager.shutdown()                                                      # as if the memory had run out
        await _wait(lambda: manager.active_count() == 0)
        assert manager.jobs[lost]["status"] == "failed" and "unexpectedly" in manager.jobs[lost]["error"]
        assert [j["id"] for j in manager.list_jobs()] == [good, lost] and "result" not in manager.list_jobs()[0]
        await _wait(lambda: not manager._processes)

        monkeypatch.setattr(manager, "MAX_KEPT_JOBS", 1)
        newest = await manager.start(BacktestConfig(strategies=["btc_trend"]))
        assert list(manager.jobs) == [newest]                                   # old results do not fill the memory
        await _wait(lambda: manager.jobs[newest]["status"] == "completed")
    asyncio.run(scenario())


def test_a_test_that_cannot_start_leaves_nothing_behind(monkeypatch):
    async def scenario():
        manager = BacktestJobManager()
        monkeypatch.setattr(backtester, "_job_process", lambda: None)           # cannot be sent to another process
        with pytest.raises(Exception):
            await manager.start(BacktestConfig(strategies=["btc_trend"]))
        assert not manager.jobs and manager.active_count() == 0
    asyncio.run(scenario())
