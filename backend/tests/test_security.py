"""The web API: login, sessions, input limits, and every request the dashboard makes."""
import asyncio
import time
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
import pytest
from fastapi.testclient import TestClient

import main
from api import auth, routes
from engine import trading_engine as engine_module
from engine.strategies.registry import STRATEGY_REGISTRY
from engine.trading_engine import trading_engine
from models.database import AsyncSessionLocal, TradeRecord
from tests.helpers import BTC, ETH, WORSE, Market, new_account

PASSWORD = "a-long-test-password"


@pytest.fixture
def client(monkeypatch):
    """The real app behind a login, with $10,000 and a made-up exchange."""
    async def idle():
        await asyncio.sleep(3600)
    monkeypatch.setattr(main, "_keep_prices_current", idle)
    monkeypatch.setattr(auth, "_ADMIN_USERNAME", "admin")
    monkeypatch.setattr(auth, "_ADMIN_PASSWORD_HASH", bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(4)).decode())
    auth.limiter._buckets.clear()
    asyncio.run(new_account())
    trading_engine.__init__()
    trading_engine._public_exchange = Market(rising={BTC, ETH})
    with TestClient(main.app, base_url="http://localhost", client=("203.0.113.9", 1234)) as c:
        _until(lambda: trading_engine.account_loaded)
        yield c


@pytest.fixture
def user(client):
    """The same, logged in."""
    client.headers["Authorization"] = f"Bearer {_token()}"
    return client


def _until(condition, seconds=5):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "waited too long"
        time.sleep(0.02)


def _token(secret=None, **claims):
    return jwt.encode({"sub": "admin", "exp": time.time() + 60, **claims}, secret or auth._JWT_SECRET, "HS256")


# ── Login ───────────────────────────────────────────────────────────────

def test_every_api_route_needs_a_login(client):
    checked = 0
    for path, methods in client.app.openapi()["paths"].items():
        if path.startswith("/api/") and not path.startswith("/api/auth/"):
            for method in methods:
                url = path.replace("{strategy_id}", "donchian").replace("{job_id}", "x")
                assert client.request(method, url).status_code == 401, (method, path)
                checked += 1
    assert checked >= 20


def test_login_gives_a_token_that_works(client):
    answer = client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD}).json()
    assert client.get("/api/overview", headers={"Authorization": f"Bearer {answer['access_token']}"}).status_code == 200
    assert client.get("/api/auth/status").json() == {"auth_required": True}


def test_only_genuine_tokens_are_accepted(client):
    good = _token()
    unsigned = jwt.encode({"sub": "admin", "exp": time.time() + 60}, None, "none")
    bad = [_token("x" * 64), _token(exp=time.time() - 1), _token(sub="someone"), unsigned, good[:-3] + "abc", ""]
    for token, status in [(good, 200)] + [(t, 401) for t in bad]:
        assert client.get("/api/overview", headers={"Authorization": f"Bearer {token}"}).status_code == status


def test_password_guessing_is_stopped(client):
    guess = {"username": "admin", "password": "wrong"}
    assert [client.post("/api/auth/login", json=guess).status_code for _ in range(6)] == [401] * 5 + [429]
    for _ in range(auth.MAX_FAILED_LOGINS):
        auth.record_failed_login("203.0.113.9")
    auth.limiter._buckets.pop("203.0.113.9:/api/auth/login")
    right = client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    assert right.status_code == 429                                    # locked out, even with the right password


def test_without_a_password_only_this_computer_has_access(client, monkeypatch):
    monkeypatch.setattr(auth, "_ADMIN_PASSWORD_HASH", "")
    assert client.get("/api/overview").status_code == 503
    local = TestClient(main.app, base_url="http://localhost", client=("127.0.0.1", 1))
    assert local.get("/api/overview").status_code == 200
    assert local.get("/api/overview", headers={"Origin": "https://evil.example"}).status_code == 503
    assert local.get("/api/overview", headers={"Host": "evil.example"}).status_code == 503


# ── Input ───────────────────────────────────────────────────────────────

def test_large_and_malformed_requests_are_refused(user, monkeypatch):
    def chunks():                                                      # no Content-Length
        for _ in range(100):
            yield b"x" * 1024
    assert user.put("/api/settings", content=chunks()).status_code == 413
    test = {"strategies": ["donchian"]}
    for bad in ({}, {"strategies": []}, {"strategies": ["unknown"]}, {**test, "days": "many"}, {**test, "days": 0},
                {**test, "symbols": ["BTC/USDT"] * 500}, {**test, "symbols": ["DOGE/USDT"]}, {**test, "mode": "x"}):
        auth.limiter._buckets.clear()
        assert user.post("/api/backtest/run", json=bad).status_code == 422, bad
    auth.limiter._buckets.clear()
    monkeypatch.setattr(routes.backtest_manager, "active_count", lambda: 2)
    assert user.post("/api/backtest/run", json=test).status_code == 429
    assert user.get("/api/trades", params={"offset": 10**20}).status_code == 422
    assert user.get("/api/trades", params={"status": "nonsense"}).status_code == 422
    assert user.post("/api/positions/close", params={"symbol": "BTC/USDT\n"}).status_code == 404


@pytest.mark.parametrize("value", ["NaN", "Infinity", r'"\ud800"'])
def test_values_that_json_cannot_express_are_refused_and_never_repeated(user, value):
    """The error message once contained the value, and answering failed."""
    for method, url, body in (
            ("POST", "/api/auth/login", '{"username": %s, "password": "my-secret"}'),
            ("PUT", "/api/settings", '{"paper_trading_enabled": true, "active_strategies": ["donchian"], "max_drawdown_percent": %s}'),
            ("PUT", "/api/settings", '{"paper_trading_enabled": true, "active_strategies": [%s], "max_drawdown_percent": 20}'),
            ("POST", "/api/backtest/run", '{"strategies": ["donchian"], "initial_balance": %s}')):
        answer = user.request(method, url, content=body % value, headers={"Content-Type": "application/json"})
        assert answer.status_code == 422 and "my-secret" not in answer.text and "ud800" not in answer.text, url
        assert answer.json()["detail"][0]["msg"]


# ── Trading ─────────────────────────────────────────────────────────────

def test_start_sell_and_stop(user):
    assert user.get("/api/overview").json()["is_running"] is False
    assert user.post("/api/bot/start").status_code == 200
    again = user.post("/api/bot/start")
    assert (again.status_code, again.json()["detail"]) == (400, "The bot is already running")
    _until(lambda: trading_engine._round_done)
    overview = user.get("/api/overview").json()
    assert overview["is_running"] and [p["symbol"] for p in overview["positions"]] == [BTC, ETH]
    assert overview["total_equity"] == pytest.approx(500 + 9_500 / WORSE) and overview["trades_version"] >= 1

    assert user.post("/api/positions/close", params={"symbol": BTC}).status_code == 200
    assert user.post("/api/positions/close", params={"symbol": BTC}).status_code == 404
    trades = user.get("/api/trades").json()
    assert [(t["symbol"], t["status"], t["exit_reason"]) for t in trades] == [(BTC, "closed", "manual_close"), (ETH, "open", None)]
    assert trades[0]["closed_at"].endswith("Z") and trades[1]["opened_at"].endswith("Z")
    assert user.get("/api/strategies/plan").json()["targets"] == {BTC: 0.475, ETH: 0.475}

    trading_engine._public_exchange.online = False
    trading_engine.market_prices.clear()
    refused = user.post("/api/positions/close-all")
    assert refused.status_code == 502 and ETH in refused.json()["detail"]
    assert user.post("/api/bot/stop").json()["unsold"] == [ETH]
    trading_engine._public_exchange.online = True
    assert user.post("/api/positions/close-all").status_code == 200
    assert user.get("/api/overview").json()["positions"] == []


def test_start_explains_a_locked_database(user, monkeypatch):
    def locked():
        raise RuntimeError("database is locked")
    monkeypatch.setattr(engine_module, "AsyncSessionLocal", locked)
    answer = user.post("/api/bot/start")
    assert answer.status_code == 503 and "Nothing was bought" in answer.json()["detail"]
    assert user.get("/api/overview").json()["is_running"] is False


def test_the_account_is_loaded_later_if_the_database_is_locked_at_first(client, monkeypatch):
    monkeypatch.setattr(main, "RESUME_RETRY_SECONDS", 0.05)
    trading_engine.__init__()
    real, tries = engine_module.AsyncSessionLocal, []

    def locked_at_first():
        tries.append(1)
        if len(tries) < 3:
            raise RuntimeError("database is locked")
        return real()
    monkeypatch.setattr(engine_module, "AsyncSessionLocal", locked_at_first)
    client.headers["Authorization"] = f"Bearer {_token()}"
    unknown = client.get("/api/overview")
    assert unknown.status_code == 503 and "could not be read" in unknown.json()["detail"]      # not an account of zero
    client.portal.call(main._resume_trading)
    assert len(tries) == 3 and client.get("/api/overview").json()["total_equity"] == 10_000


def test_the_drawdown_limit_can_be_reset_only_when_it_is_active(user):
    assert user.post("/api/bot/reset-drawdown").status_code == 400
    trading_engine.risk_manager.peak_portfolio_value = 50_000.0
    trading_engine.risk_manager.circuit_breaker_active = True
    assert user.post("/api/bot/reset-drawdown").status_code == 200
    assert user.get("/api/overview").json()["current_drawdown"] == 0


# ── Settings and strategies ─────────────────────────────────────────────

def test_real_trading_stays_locked(user, monkeypatch):
    settings = {**user.get("/api/settings").json(), "paper_trading_enabled": False}
    for value, reason in (("true", "locked"), ("", "locked"), ("false", "API_KEY")):       # "false" still lacks exchange keys
        monkeypatch.setenv("PAPER_TRADING", value)
        refused = user.put("/api/settings", json=settings)
        assert refused.status_code == 400 and reason in refused.json()["detail"]
    assert user.get("/api/settings").json()["paper_trading_enabled"] is True


def test_settings_are_saved_and_used(user):
    settings = user.get("/api/settings").json()
    assert settings == {"paper_trading_enabled": True, "paper_balance": 10_000, "max_drawdown_percent": 50,
                        "active_strategies": ["btc_trend"]}
    user.post("/api/bot/start")
    _until(lambda: trading_engine._round_done)
    cash = trading_engine.paper_balance
    new = {**settings, "paper_balance": None, "active_strategies": ["donchian", "donchian", "encoder"], "max_drawdown_percent": 30}
    answer = user.put("/api/settings", json=new).json()                                    # trades changed the balance meanwhile
    assert answer["paper_balance"] == pytest.approx(cash) == trading_engine.paper_balance and cash < 1_000
    assert answer["active_strategies"] == ["donchian", "encoder"] == trading_engine.active_strategy_names
    assert trading_engine.risk_manager.max_drawdown_percent == 30 and answer["mode_waits_for_start"] is False
    user.put("/api/settings", json={**new, "paper_balance": 5_000})
    assert trading_engine.paper_balance == 5_000 == user.get("/api/settings").json()["paper_balance"]
    assert user.put("/api/settings", json={**new, "active_strategies": []}).status_code == 422


def test_deploy_uses_the_best_strategy_and_never_buy_and_hold(user, monkeypatch):
    jobs = {}
    monkeypatch.setattr(routes.backtest_manager, "jobs", jobs)
    for best, active in (("donchian", ["donchian"]), ("combined", ["btc_trend", "donchian"])):
        jobs["done"] = {"status": "completed", "config": {"strategies": ["btc_trend", "donchian"]},
                        "result": {"winner": "hold_btc", "best": best}}
        assert user.post("/api/backtest/apply/done").json()["active_strategies"] == active
        assert user.get("/api/settings").json()["active_strategies"] == active == trading_engine.active_strategy_names
    jobs["done"]["status"] = "failed"
    assert user.post("/api/backtest/apply/done").status_code == 400
    assert user.post("/api/backtest/apply/gone").status_code == 404


def test_a_paused_strategy_stays_paused_after_a_restart(user, monkeypatch):
    encoder = STRATEGY_REGISTRY["encoder"]
    monkeypatch.setattr(encoder, "enabled", True)
    assert user.patch("/api/strategies/unknown/toggle").status_code == 404
    for enabled in (False, True):
        assert user.patch("/api/strategies/encoder/toggle").json()["enabled"] is enabled
        encoder.enabled = not enabled                                  # whatever the new process starts with
        user.portal.call(trading_engine._load_account)
        assert encoder.enabled is enabled
        shown = next(s for s in user.get("/api/strategies").json() if s["id"] == "encoder")
        assert shown["enabled"] is enabled and shown["picks_top"] == 20 and not shown["selected"]


# ── Results ─────────────────────────────────────────────────────────────

def _trade(days_ago, result=None, symbol=BTC, strategy="A", **values):
    now = datetime.now(timezone.utc)
    closed = {} if result is None else {
        "status": "closed", "profit_loss": result, "closed_at": now - timedelta(days=days_ago), "exit_reason": "rebalance"}
    return TradeRecord(**{"symbol": symbol, "side": "BUY", "strategy": strategy, "entry_price": 1.0, "quantity": 1.0,
                          "status": "open", "is_paper_trade": True, "opened_at": now - timedelta(days=days_ago + 1), **closed, **values})


def _insert(client, *trades):
    async def insert():
        async with AsyncSessionLocal() as session:
            session.add_all(trades)
            await session.commit()
    client.portal.call(insert)


def test_results_of_closed_trades(user):
    empty = user.get("/api/analytics/summary").json()
    assert empty["closed_trades"] == 0 and empty["win_rate"] is None and empty["profit_factor"] is None
    assert user.get("/api/analytics/pnl-chart").json() == []
    _insert(user, _trade(40, 100), _trade(3, -30), _trade(3, 10), _trade(0, 20, strategy="A + B"), _trade(0),
            _trade(0, 999, is_paper_trade=False))                      # real money is counted separately
    assert user.get("/api/analytics/summary").json() == {
        "closed_trades": 4, "wins": 3, "losses": 1, "win_rate": 75.0, "profit_factor": 4.33,
        "realized_today": 20, "realized_7_days": 0}
    chart = user.get("/api/analytics/pnl-chart", params={"days": 7}).json()
    assert [p["pnl"] for p in chart] == [0, 0, 0, -20, 0, 0, 20] and [p["cumulative_pnl"] for p in chart] == [100] * 3 + [80] * 3 + [100]
    assert chart[-1]["date"] == str(datetime.now(timezone.utc).date())
    whole = user.get("/api/analytics/pnl-chart", params={"days": 90}).json()
    assert len(whole) == 42 and [p["cumulative_pnl"] for p in whole[:2]] == [0, 100]        # from the day before the first one
    shared = user.get("/api/analytics/strategy-performance").json()
    assert [(s["strategy"], s["total_trades"], s["win_rate"], s["total_pnl"]) for s in shared] == [("A", 3, 66.7, 80), ("A + B", 1, 100, 20)]


def test_trade_history_shows_the_latest_purchase_or_sale_first(user):
    _insert(user, _trade(5, symbol="OLD/USDT"), _trade(1, 5, symbol="SOLD/USDT", opened_at=datetime(2024, 1, 1)),
            _trade(2, symbol=ETH))
    assert [t["symbol"] for t in user.get("/api/trades").json()] == ["SOLD/USDT", ETH, "OLD/USDT"]
    assert [t["symbol"] for t in user.get("/api/trades", params={"limit": 1, "offset": 1}).json()] == [ETH]
    for search, found in (("eth", 1), (" sold/usdt ", 1), ("%", 0), ("usdt", 3)):
        assert user.get("/api/trades/count", params={"symbol": search}).json()["count"] == found, search
    assert user.get("/api/trades/count", params={"status": "open"}).json()["count"] == 2


def test_errors_never_show_internal_details(client, monkeypatch):
    monkeypatch.setattr(trading_engine, "overview", lambda: 1 / 0)
    quiet = TestClient(main.app, base_url="http://localhost", raise_server_exceptions=False)
    answer = quiet.get("/api/overview", headers={"Authorization": f"Bearer {_token()}"})
    assert answer.status_code == 500 and answer.json() == {"detail": "Internal server error"}
