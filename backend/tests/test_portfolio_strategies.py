import http.client
import json

import numpy as np
import pandas as pd
import pytest

from engine import llm_client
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


def test_donchian_enters_on_high_and_exits_below_rising_stop():
    close = pd.DataFrame({"X": [10, 11, 12, 14, 16, 15.5, 13, 12, 20.0]})
    # n=3: long at 12 (3-day high, stop 11), stop rises to 13 then 14; 13 is below it; 20 is a new high
    assert donchian_score(close, (3,))["X"].tolist() == [0, 0, 1, 1, 1, 1, 0, 0, 1]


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
    answer = '{"view": "v", "multipliers": {"A1": %s, "A2": 1}}'
    for bad in ("no json", '{"view": "v", "multipliers": {"A1": 1}}', '{"multipliers": [1, 1]}', answer % "NaN", answer % "Infinity"):
        with pytest.raises(ValueError):
            llm_strategy.parse_reply(bad, labels, score)
    # Some models think aloud first, also with braces, or explain themselves afterwards
    for text in ("I weigh {risk} first: {\"A1\": 2}. Final: %s", "%s I chose {A1} because of its {trend}.", "```json\n%s\n```",
                 answer % 0.1 + " No, better: %s"):
        parsed = llm_strategy.parse_reply(text % (answer % 0.7), labels, score)
        assert parsed["multipliers"]["BTC/USDT"] == 0.7, text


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


def test_unreadable_answers_and_files_never_stop_trading(panel, monkeypatch, tmp_path):
    monkeypatch.setattr(llm_strategy, "HISTORY_FILE", tmp_path / "none.json")
    monkeypatch.setattr(llm_strategy, "LIVE_FILE", tmp_path / "live.json")
    monkeypatch.setattr(llm_client, "is_configured", lambda: True)
    monkeypatch.setattr("engine.market_context.fetch_context", lambda _: None)
    (tmp_path / "live.json").write_text('{"2024-01-07": {"view": "cut off', encoding="utf-8")
    plain = DonchianEnsembleStrategy(top_n=10).weights_history(panel)
    strategy = llm_strategy.LLMOverseerStrategy()
    assert strategy.latest_decision() == {}
    for problem in (RuntimeError("anything"), OSError("disk full")):
        def answer(*_, **__):
            raise problem
        monkeypatch.setattr(llm_client, "complete", answer)
        monkeypatch.setattr(strategy, "_last_attempt", None)
        strategy.prepare_live(panel)
        pd.testing.assert_frame_equal(strategy.weights_history(panel), plain)


@pytest.mark.parametrize("problem", [ConnectionResetError("cut off"), http.client.IncompleteRead(b"half"), TimeoutError(), ValueError("not JSON")])
def test_a_broken_connection_to_the_models_is_an_llm_error(problem, monkeypatch):
    def fail(*_, **__):
        raise problem
    monkeypatch.setattr(llm_client.urllib.request, "urlopen", fail)
    with pytest.raises(llm_client.LLMError, match=type(problem).__name__):
        llm_client._request("https://example.invalid", {}, None, 1)


def test_saved_decisions_are_replaced_in_one_step(tmp_path):
    path = tmp_path / "live.json"
    llm_strategy.save_decisions(path, {"2026-12-20": {"view": "a"}, "2026-12-13": {"view": "b"}})
    assert list(llm_strategy.load_decisions(path)) == ["2026-12-13", "2026-12-20"]
    assert [f.name for f in tmp_path.iterdir()] == ["live.json"]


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


def test_llm_has_a_decision_for_every_week_of_the_longest_backtest():
    decisions = llm_strategy.load_decisions(llm_strategy.HISTORY_FILE)
    first = pd.Timestamp("2026-12-20") - pd.Timedelta(days=2920)
    missing = [d for d in pd.date_range(first, "2026-12-20", freq="W-SUN") if f"{d:%Y-%m-%d}" not in decisions]
    assert not missing


