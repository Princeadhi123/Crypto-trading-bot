import numpy as np
import pandas as pd
import pytest

from engine import llm_client
from engine.portfolio_backtester import simulate, trade_mask
from engine.strategies import encoder_strategy, llm_strategy
from engine.strategies.btc_trend_strategy import BtcTrendStrategy
from engine.strategies.donchian_strategy import DonchianEnsembleStrategy, donchian_score
from engine.strategies.portfolio_strategy import MAX_COIN_WEIGHT, MAX_GROSS

STRATEGIES = [DonchianEnsembleStrategy, encoder_strategy.EncoderFilterStrategy,
              llm_strategy.LLMOverseerStrategy, BtcTrendStrategy]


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
    if strategy is not BtcTrendStrategy:
        assert weights.max().max() <= MAX_COIN_WEIGHT + 1e-9


def test_live_weights_match_history(panel):
    frames = {s: pd.DataFrame({"timestamp": panel["close"].index, "open": panel["open"][s], "high": panel["high"][s],
                               "low": panel["low"][s], "close": panel["close"][s],
                               "volume": panel["quote_volume"][s] / panel["close"][s]}).dropna()
              for s in panel["close"]}
    for strategy in (DonchianEnsembleStrategy(), encoder_strategy.EncoderFilterStrategy()):
        expected = strategy.weights_history(panel).iloc[-1]
        assert strategy.target_weights(frames) == pytest.approx(expected.to_dict(), abs=1e-6)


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
    x = np.random.default_rng(0).normal(size=(7, encoder_strategy.SEQ_DAYS, len(encoder_strategy.FEATURES))).astype(np.float32)
    params = {k: v.numpy() for k, v in model.state_dict().items()}
    with torch.no_grad():
        expected = model(torch.from_numpy(x)[None], torch.ones(1, 7, dtype=torch.bool))[0].numpy()
    np.testing.assert_allclose(encoder_strategy.forward(params, x), expected, atol=1e-5)


def test_encoder_never_uses_a_model_from_the_future():
    years = encoder_strategy.available_years()
    assert encoder_strategy.models_for(years[0] - 1) == []
    assert encoder_strategy.models_for(years[-1] + 1) is encoder_strategy.load_models(years[-1])


def test_llm_prompt_hides_names_dates_and_prices(panel):
    date = panel["close"].index[700]
    score = donchian_score(panel["close"])
    mask = llm_strategy.universe_mask(panel, 10)
    prompt, labels = llm_strategy.build_prompt(date, panel, score, mask, None)
    assert set(labels.values()) == set(mask.columns[mask.loc[date]])
    for secret in ["BTC", "USDT", "Bitcoin", str(date.year), *(s.split("/")[0] + " " for s in labels.values())]:
        assert secret not in prompt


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
    pd.testing.assert_frame_equal(strategy.weights_history(panel), DonchianEnsembleStrategy(top_n=10).weights_history(panel))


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
        assert job["result"]["trades"][0]["opened_at"][:10] == period["start"]      # it can buy on day one


def test_backtest_names_the_strategy_that_shortens_it():
    from engine.backtester import BacktestConfig, _tested_period
    from engine.trading_engine import STRATEGY_REGISTRY as registry
    first = registry["llm_overseer"].first_backtest_day()
    curve = [{"timestamp": str(first)}, {"timestamp": "2026-12-22 00:00:00"}]
    every = ["btc_trend", "donchian", "llm_overseer", "encoder"]
    period = _tested_period({"runs": {"x": {"equity_curve": curve}}}, registry, BacktestConfig(symbols=[], days=1825, strategies=every))
    assert period["short"] and period["limited_by"] == registry["llm_overseer"].name and period["days"] < 1100
