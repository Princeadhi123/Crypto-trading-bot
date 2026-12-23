import json

import numpy as np
import pandas as pd
import pytest

from engine import llm_client
from engine.portfolio_backtester import simulate, trade_mask
from engine.strategies import encoder_strategy, llm_strategy
from engine.strategies.btc_trend_strategy import BtcTrendStrategy
from engine.strategies.donchian_strategy import DonchianEnsembleStrategy, donchian_score
from engine.strategies.portfolio_strategy import MAX_COIN_WEIGHT, MAX_GROSS
from engine.strategies.trend_mix_strategy import TrendMixStrategy

STRATEGIES = [DonchianEnsembleStrategy, encoder_strategy.EncoderFilterStrategy,
              llm_strategy.LLMOverseerStrategy, BtcTrendStrategy, TrendMixStrategy]


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_no_look_ahead(strategy, panel):
    """Hiding the future must not change past weights."""
    full = strategy().weights_history(panel)
    for cut in (500, 640, 731):
        past = strategy().weights_history({k: v.iloc[:cut] for k, v in panel.items()})
        pd.testing.assert_frame_equal(past, full.iloc[:cut], check_freq=False)


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_weights_are_long_only_and_unlevered(strategy, panel):
    weights = strategy().weights_history(panel)
    assert (weights >= 0).all().all()
    assert weights.sum(axis=1).max() <= MAX_GROSS + 1e-9
    assert weights.sum().sum() > 0
    if strategy not in (BtcTrendStrategy, TrendMixStrategy):
        assert weights.max().max() <= MAX_COIN_WEIGHT + 1e-9


def test_live_weights_match_history(panel):
    frames = {s: pd.DataFrame({"timestamp": panel["close"].index, "open": panel["open"][s], "high": panel["high"][s],
                               "low": panel["low"][s], "close": panel["close"][s],
                               "volume": panel["quote_volume"][s] / panel["close"][s]}).dropna()
              for s in panel["close"]}
    for strategy in (DonchianEnsembleStrategy(), encoder_strategy.EncoderFilterStrategy(), TrendMixStrategy()):
        expected = strategy.weights_history(panel).iloc[-1]
        assert strategy.target_weights(frames) == pytest.approx(expected.to_dict(), abs=1e-6)


def test_trend_mix_holds_full_half_or_nothing():
    dates = pd.date_range("2024-01-01", periods=300)
    up = pd.Series(np.linspace(100, 200, 300), index=dates)
    rebound = pd.Series([200.0] * 200 + [100.0] * 95 + [110.0] * 5, index=dates)     # above its 50-day average only
    strategy, full = TrendMixStrategy(), BtcTrendStrategy().allocation / 2

    def last(**coins):
        return strategy.weights_history({"close": pd.DataFrame(coins)}).iloc[-1].to_dict()
    both = {"BTC/USDT": up, "ETH/USDT": rebound, "SOL/USDT": up}
    assert last(**both) == pytest.approx({"BTC/USDT": full, "ETH/USDT": full / 2, "SOL/USDT": 0})
    assert last(**{"BTC/USDT": up[::-1].set_axis(dates)}) == {"BTC/USDT": 0}
    assert last(**{"BTC/USDT": up}) == pytest.approx({"BTC/USDT": full})      # no price for ETH: its half stays in cash


def test_every_strategy_is_accepted_by_the_api():
    from api import auth
    from engine.trading_engine import STRATEGY_REGISTRY
    from models import schemas
    assert set(STRATEGY_REGISTRY) == auth._VALID_STRATEGY_IDS == schemas._ALLOWED_STRATEGIES
    assert schemas.BotSettingsSchema().active_strategies == ["btc_trend"]     # new strategies start switched off


def test_donchian_enters_on_high_and_exits_below_rising_stop():
    close = pd.DataFrame({"X": [10, 11, 12, 14, 16, 15.5, 13, 12, 20.0]})
    # n=3: long at 12 (3-day high, stop 11), stop rises to 13 then 14; 13 is below it; 20 is a new high
    assert donchian_score(close, (3,))["X"].tolist() == [0, 0, 1, 1, 1, 1, 0, 0, 1]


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


def test_encoder_numpy_matches_pytorch():
    torch = pytest.importorskip("torch")
    from research.train_encoder import Encoder
    model = Encoder().eval()
    members = np.array([[1, 1, 0, 1, 1], [0, 1, 1, 1, 0]], dtype=bool)              # two days, the universe changes
    x = np.random.default_rng(0).normal(size=(7, encoder_strategy.SEQ_DAYS, len(encoder_strategy.FEATURES))).astype(np.float32)
    params = {k: v.numpy() for k, v in model.state_dict().items()}
    np.testing.assert_allclose(encoder_strategy.forward(params, x, members)[members], 1.0, atol=1e-6)    # untrained: the plain rule
    with torch.no_grad():
        for weight in model.parameters():
            weight.add_(torch.randn_like(weight) * 0.3)
        expected = model(torch.from_numpy(x), torch.from_numpy(members)).numpy()
    params = {k: v.numpy() for k, v in model.state_dict().items()}
    result = encoder_strategy.forward(params, x, members)
    assert result[members].std() > 0.01
    np.testing.assert_allclose(result[members], expected[members], atol=1e-5)


def test_encoder_never_uses_a_model_from_the_future():
    years = encoder_strategy.available_years()
    for year in years:
        assert encoder_strategy.models_for(year) is encoder_strategy.load_models(year)
    # Before the first model there is none that is clean, and the strategy says so
    assert encoder_strategy.models_for(years[0] - 1) is encoder_strategy.load_models(years[0])
    assert encoder_strategy.EncoderFilterStrategy().unseen_since() == pd.Timestamp(f"{years[0]}-01-01")
    assert encoder_strategy.models_for(years[-1] + 1) is encoder_strategy.load_models(years[-1])


def test_llm_prompt_hides_names_dates_and_prices(panel):
    date = panel["close"].index[700]
    score = donchian_score(panel["close"])
    mask = llm_strategy.universe_mask(panel, 10)
    prompt, labels = llm_strategy.build_prompt(date, panel, score, mask, None)
    assert set(labels.values()) == set(mask.columns[mask.loc[date]])
    for secret in ["BTC", "USDT", "Bitcoin", str(date.year), *(s.split("/")[0] + " " for s in labels.values())]:
        assert secret not in prompt


def test_llm_question_does_not_depend_on_the_order_of_the_coins(panel):
    """The running bot and the stored history list the coins in different orders."""
    date = panel["close"].index[700]

    def question(p):
        return llm_strategy.build_prompt(date, p, donchian_score(p["close"]), llm_strategy.universe_mask(p, 10), None)
    assert question(panel) == question({field: frame[frame.columns[::-1]] for field, frame in panel.items()})


def test_llm_reply_is_bounded_and_ignores_flat_coins():
    labels, score = {"A1": "BTC/USDT", "A2": "ETH/USDT"}, pd.Series({"BTC/USDT": 0.5, "ETH/USDT": 0.0})
    parsed = llm_strategy.parse_reply('ok {"view": "v", "multipliers": {"A1": 9, "A2": 0}}', labels, score)
    assert parsed["multipliers"] == {"BTC/USDT": 1.5, "ETH/USDT": 1.0}
    for bad in ("no json", '{"view": "v", "multipliers": {"A1": 1}}'):
        with pytest.raises(ValueError):
            llm_strategy.parse_reply(bad, labels, score)


def test_llm_failure_falls_back_to_the_trend_rule(panel, monkeypatch, tmp_path):
    monkeypatch.setattr(llm_strategy, "HISTORY_FILE", tmp_path / "none.json")
    monkeypatch.setattr(llm_strategy, "LIVE_FILE", tmp_path / "live.json")
    monkeypatch.setattr(llm_client, "is_configured", lambda: True)

    def fail(*_, **__):
        raise llm_client.LLMError("down")
    monkeypatch.setattr(llm_client, "complete", fail)
    monkeypatch.setattr("engine.market_context.fetch_context", fail)
    strategy = llm_strategy.LLMOverseerStrategy()
    strategy.prepare_live(panel)
    assert not (tmp_path / "live.json").exists()
    pd.testing.assert_frame_equal(strategy.weights_history(panel), DonchianEnsembleStrategy(top_n=10).weights_history(panel))


def test_llm_panel_averages_the_votes_it_gets(panel, monkeypatch, tmp_path):
    monkeypatch.setattr(llm_strategy, "HISTORY_FILE", tmp_path / "none.json")
    monkeypatch.setattr(llm_strategy, "LIVE_FILE", tmp_path / "live.json")
    monkeypatch.setattr(llm_client, "is_configured", lambda: True)
    monkeypatch.setattr("engine.market_context.fetch_context", lambda _: None)
    monkeypatch.setattr(llm_strategy, "donchian_score", lambda close: close.notna() * 0.5)      # every coin in a trend
    sizes = dict(zip(llm_strategy.MODELS, (0.5, 0.8, 1.4, None, "no answer")))

    def answer(prompt, model, max_tokens, timeout):
        assert max_tokens == llm_strategy.MODELS[model]
        if sizes[model] is None:
            raise llm_client.LLMError("retired")
        labels = [line.split(" |")[0] for line in prompt.splitlines() if line.startswith("A") and " | " in line]
        return json.dumps({"view": model, "multipliers": {x: sizes[model] for x in labels}}) if sizes[model] != "no answer" else ""
    monkeypatch.setattr(llm_client, "complete", answer)
    strategy = llm_strategy.LLMOverseerStrategy()
    strategy.prepare_live(panel)
    decision = strategy.latest_decision()
    assert decision["view"] == "kimi-k3.1-pro" and list(decision["votes"]) == ["kimi-k3.1-pro", "glm-5.3", "gemma-4-31b"]
    assert set(decision["multipliers"].values()) == {0.9}                          # the average of the three answers
    with pytest.raises(ValueError):                                                # two answers are too few
        llm_strategy.combine_votes({m: {"view": "", "multipliers": {"BTC/USDT": 1.0}} for m in ("glm-5.3", "gemma-4-31b")})


def test_every_stored_decision_is_the_average_of_its_votes():
    decisions = llm_strategy.load_decisions(llm_strategy.HISTORY_FILE)
    for day, decision in decisions.items():
        assert len(decision["votes"]) >= llm_strategy.MIN_VOTES and set(decision["votes"]) <= set(llm_strategy.MODELS), day
        assert list(decision["multipliers"].values()) == pytest.approx(np.mean(list(decision["votes"].values()), axis=0), abs=1e-3)
        assert day < "2024" or len(decision["votes"]) == len(llm_strategy.MODELS), day


def test_backtest_covers_the_requested_days(monkeypatch):
    """The 200-day average is warmed up before the requested period, not inside it."""
    from engine import backtester
    from engine.trading_engine import STRATEGY_REGISTRY

    def history(symbol, timeframe, days):
        dates = pd.date_range(end="2026-12-23", periods=days + 1, freq="D")
        close = 100 * np.exp(np.linspace(0, 1, len(dates)))
        return pd.DataFrame({"timestamp": dates, "open": close, "high": close, "low": close, "close": close, "volume": 1.0})
    monkeypatch.setattr(backtester.Backtester, "fetch_history_sync", staticmethod(history))
    for days in (30, 1000):
        job = {}
        config = backtester.BacktestConfig(symbols=["BTC/USDT", "ETH/USDT"], days=days, strategies=["btc_trend"])
        backtester._execute_backtest_job(job, STRATEGY_REGISTRY, config, {"max_drawdown_percent": 50.0})
        assert job["status"] == "completed", job.get("error")
        period = job["period"]
        assert abs(period["days"] - days) <= 1 and not period["short"] and period["end"] == "2026-12-22"
        runs = job["result"]["runs"]
        assert runs["btc_trend"]["trades"][0]["opened_at"][:10] == period["start"]  # it can buy on day one
        hold = [point["timestamp"][:10] for point in runs["hold_btc"]["equity_curve"]]
        assert (hold[0], hold[-1]) == (period["start"], period["end"])              # buy and hold: the same days


def test_llm_has_a_decision_for_every_week_of_the_longest_backtest():
    decisions = llm_strategy.load_decisions(llm_strategy.HISTORY_FILE)
    first = pd.Timestamp("2026-12-20") - pd.Timedelta(days=2920)
    missing = [d for d in pd.date_range(first, "2026-12-20", freq="W-SUN") if f"{d:%Y-%m-%d}" not in decisions]
    assert not missing


def test_a_model_wins_only_if_it_is_also_ahead_in_the_years_it_cannot_know():
    from engine.backtester import _leaderboard

    def board(encoder, may_win=("encoder", "donchian", "hold_btc")):
        returns = {"encoder": encoder, "donchian": (500, 20), "hold_btc": (700, 5)}
        reports = {name: {"metrics": {"total_return_pct": total, "unseen_return_pct": unseen}} for name, (total, unseen) in returns.items()}
        result = _leaderboard(reports, set(may_win), {"encoder"} & set(may_win))
        return result["winner"], result["best"]
    assert board((900, 30)) == ("encoder", "encoder")
    assert board((900, 10)) == ("hold_btc", "donchian")                        # good only in years it may know
    assert board((900, 30), may_win=("donchian", "hold_btc")) == ("hold_btc", "donchian")
    assert board((400, 30)) == ("hold_btc", "donchian")


def test_backtest_marks_years_a_model_may_know_and_picks_the_winner_without_them(panel, monkeypatch):
    from engine import backtester
    from engine.trading_engine import STRATEGY_REGISTRY as registry
    monkeypatch.setattr("engine.candles.download_universe", dict)
    monkeypatch.setattr(backtester, "panel_from_frames", lambda _: panel)
    last = panel["close"].index[-1]
    cutoff = last - pd.Timedelta(days=400)
    monkeypatch.setattr(llm_strategy, "MODEL_KNOWS_UNTIL", cutoff)
    monkeypatch.setattr(encoder_strategy.EncoderFilterStrategy, "unseen_since", lambda self: None)

    def run(days):
        job = {}
        config = backtester.BacktestConfig(symbols=[], days=days, strategies=["donchian", "llm_overseer"], mode="compare")
        backtester._execute_backtest_job(job, registry, config, {"max_drawdown_percent": 100.0})
        assert job["status"] == "completed", job.get("error")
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
    from engine import backtester
    from engine.trading_engine import STRATEGY_REGISTRY as registry
    close = panel["close"].copy()
    monkeypatch.setattr("engine.candles.download_universe", dict)
    monkeypatch.setattr(backtester, "panel_from_frames",
                        lambda _: {**{f: close for f in ("open", "high", "low", "close")}, "quote_volume": panel["quote_volume"]})

    def run(growth, strategies, mode="compare"):
        close["BTC/USDT"] = 100 * np.exp(growth * np.arange(len(close)))
        job, config = {}, backtester.BacktestConfig(symbols=["BTC/USDT", "ETH/USDT"], days=300, strategies=strategies, mode=mode)
        backtester._execute_backtest_job(job, registry, config, {"max_drawdown_percent": 20.0})
        assert job["status"] == "completed", job.get("error")
        return job["result"]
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


def test_backtest_before_binance_joins_both_price_sources(monkeypatch):
    from engine import backtester, early_history
    from engine.trading_engine import STRATEGY_REGISTRY as registry
    era, last = early_history.BINANCE_ERA, pd.Timestamp.now().normalize() - pd.Timedelta(days=1)

    def prices(start, end, coins):
        days = pd.date_range(start, end, freq="D")
        growth = (days - early_history.FIRST_PRICE).days.to_numpy() * 0.001
        close = pd.DataFrame({c: np.exp(growth) for c in coins}, index=days)
        return {**{f: close for f in ("open", "high", "low", "close")}, "quote_volume": close * 0 + 1e9}
    recent = prices("2017-08-17", last, ["BTC/USDT", "ETH/USDT", "ADA/USDT"])
    old = prices(early_history.FIRST_PRICE, era - pd.Timedelta(days=1), ["BTC/USDT", "ETH/USDT", "MAID/USDT"])
    old["close"].loc[:"2015-08-07", "ETH/USDT"] = np.nan                       # Ethereum did not exist yet
    monkeypatch.setattr("engine.candles.download_universe", dict)
    monkeypatch.setattr(backtester, "panel_from_frames", lambda _: recent)
    monkeypatch.setattr(early_history, "load_early_panel", lambda: old)

    def run(symbols, days=8000, strategies=("btc_trend",)):
        job = {}
        config = backtester.BacktestConfig(symbols=symbols, days=days, strategies=list(strategies))
        backtester._execute_backtest_job(job, registry, config, {"max_drawdown_percent": 100.0})
        assert job["status"] == "completed", job.get("error")
        return job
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
    import gzip
    from engine import early_history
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
