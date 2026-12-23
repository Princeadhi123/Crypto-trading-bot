"""Login, sessions, input limits and trade safety."""
import asyncio
import time

import bcrypt
import jwt
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import main
from api import auth, routes
from engine.trading_engine import STRATEGY_REGISTRY, TradingEngine, trading_engine
from models.database import AsyncSessionLocal, BotSettings
from tests.test_portfolio_execution import BTC, ETH, _engine, _rows

PASSWORD = "a-long-test-password"


@pytest.fixture
def client(monkeypatch):
    """The real app behind a login, without network access."""
    async def idle():
        await asyncio.sleep(3600)
    monkeypatch.setattr(main, "_live_price_refresh_loop", idle)
    monkeypatch.setattr(TradingEngine, "_run_trend_cycle", lambda self: asyncio.sleep(0))
    monkeypatch.setattr(auth, "_ADMIN_USERNAME", "admin")
    monkeypatch.setattr(auth, "_ADMIN_PASSWORD_HASH", bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(4)).decode())
    auth._limiter._buckets.clear()
    with TestClient(main.app, base_url="http://localhost", client=("203.0.113.9", 1234)) as c:
        yield c
        c.post("/api/bot/stop", headers={"Authorization": f"Bearer {_token()}"})


def _login(client):
    auth._limiter._buckets.clear()
    token = client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _token(secret=None, **claims):
    return jwt.encode({"sub": "admin", "exp": time.time() + 60, **claims}, secret or auth._JWT_SECRET, "HS256")


def test_every_api_route_needs_a_login(client):
    paths = client.app.openapi()["paths"]
    checked = 0
    for path, methods in paths.items():
        if path.startswith("/api/") and not path.startswith("/api/auth/"):
            for method in methods:
                url = path.replace("{strategy_id}", "donchian").replace("{job_id}", "x")
                assert client.request(method, url).status_code == 401, (method, path)
                checked += 1
    assert checked >= 20


def test_only_genuine_tokens_are_accepted(client):
    good = _token()
    unsigned = jwt.encode({"sub": "admin", "exp": time.time() + 60}, None, "none")
    bad = [_token("x" * 64), _token(exp=time.time() - 1), _token(sub="someone"), unsigned, good[:-3] + "abc", ""]
    for token, status in [(good, 200)] + [(t, 401) for t in bad]:
        assert client.get("/api/status", headers={"Authorization": f"Bearer {token}"}).status_code == status


def test_password_guessing_is_stopped(client):
    guess = {"username": "admin", "password": "wrong"}
    assert [client.post("/api/auth/login", json=guess).status_code for _ in range(6)] == [401] * 5 + [429]
    for _ in range(auth.MAX_FAILED_LOGINS):
        auth.record_failed_login("203.0.113.9")
    auth._limiter._buckets.pop("203.0.113.9:/api/auth/login")
    right = client.post("/api/auth/login", json={"username": "admin", "password": PASSWORD})
    assert right.status_code == 429                                    # locked out, even with the right password


def test_without_a_password_only_this_computer_has_access(client, monkeypatch):
    monkeypatch.setattr(auth, "_ADMIN_PASSWORD_HASH", "")
    assert client.get("/api/status").status_code == 503
    local = TestClient(main.app, base_url="http://localhost", client=("127.0.0.1", 1))
    assert local.get("/api/status").status_code == 200
    assert local.get("/api/status", headers={"Origin": "https://evil.example"}).status_code == 503
    assert local.get("/api/status", headers={"Host": "evil.example"}).status_code == 503


def test_websocket_needs_a_token_outside_the_url(client):
    for kwargs in ({}, {"subprotocols": ["cryptobot"]}, {"subprotocols": ["cryptobot", "nonsense"]}):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws", **kwargs):
                pass
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws?token={_token()}"):
            pass
    with client.websocket_connect("/ws", subprotocols=["cryptobot", _token(exp=time.time() + 2)]) as ws:
        ws.send_text("[1]")                                            # odd input is ignored
        ws.send_json({"action": "ping"})
        assert ws.accepted_subprotocol == "cryptobot" and ws.receive_json()["event"] == "pong"
        with pytest.raises(WebSocketDisconnect):                       # closed when the login expires
            ws.receive_json()


def test_large_and_malformed_requests_are_refused(client):
    headers = _login(client)
    def chunks():                                                      # no Content-Length
        for _ in range(100):
            yield b"x" * 1024
    assert client.put("/api/settings", content=chunks(), headers=headers).status_code == 413
    for bad in ({"days": "many"}, {"days": 0}, {"initial_balance": "NaN"}, {"symbols": ["BTC/USDT"] * 500}, {"mode": "x"}):
        assert client.post("/api/backtest/run", json=bad, headers=headers).status_code == 422
        auth._limiter._buckets.clear()
    monkey = type("Busy", (), {"active_count": lambda self: 2})()
    original, routes.backtest_manager = routes.backtest_manager, monkey
    try:
        assert client.post("/api/backtest/run", json={}, headers=headers).status_code == 429
    finally:
        routes.backtest_manager = original
    assert client.post("/api/positions/close", params={"symbol": "BTC/USDT\n"}, headers=headers).status_code == 422


def test_real_trading_stays_locked(client, monkeypatch):
    headers = _login(client)
    settings = {**client.get("/api/settings", headers=headers).json(), "paper_trading_enabled": False}
    for value in ("true", "", "false"):                                # "false" still lacks exchange keys
        monkeypatch.setenv("PAPER_TRADING", value)
        assert client.put("/api/settings", json=settings, headers=headers).status_code == 400
    assert client.get("/api/settings", headers=headers).json()["paper_trading_enabled"] is True


def test_saving_settings_keeps_the_traded_balance(client):
    headers = _login(client)
    settings = client.get("/api/settings", headers=headers).json()
    client.post("/api/bot/start", headers=headers)
    trading_engine.paper_balance = 4321.0
    saved = client.put("/api/settings", json={**settings, "paper_balance": None}, headers=headers)
    assert saved.status_code == 200 and trading_engine.paper_balance == 4321.0
    client.put("/api/settings", json={**settings, "paper_balance": 5000.0}, headers=headers)
    assert trading_engine.paper_balance == 5000.0


def test_deploy_uses_the_best_strategy_and_never_buy_and_hold(client):
    headers = _login(client)
    before = client.get("/api/settings", headers=headers).json()
    try:
        for best, active in (("donchian", ["donchian"]), ("combined", ["btc_trend", "donchian"])):
            routes.backtest_manager.jobs["done"] = {
                "status": "completed", "config": {"strategies": ["btc_trend", "donchian"]}, "result": {"winner": "hold_btc", "best": best}}
            assert client.post("/api/backtest/apply/done", headers=headers).json()["active_strategies"] == active
    finally:
        del routes.backtest_manager.jobs["done"]
        client.put("/api/settings", json=before, headers=headers)


def test_paused_strategy_stays_paused_after_a_restart(client):
    headers = _login(client)
    try:
        assert client.patch("/api/strategies/encoder/toggle", headers=headers).json()["enabled"] is False
        STRATEGY_REGISTRY["encoder"].enabled = True                    # a new process starts like this
        client.portal.call(routes.resume_after_restart)
        assert STRATEGY_REGISTRY["encoder"].enabled is False
        assert client.patch("/api/strategies/encoder/toggle", headers=headers).json()["enabled"] is True
        client.portal.call(routes.resume_after_restart)
        assert STRATEGY_REGISTRY["encoder"].enabled is True
    finally:
        STRATEGY_REGISTRY["encoder"].enabled = True


def test_restart_keeps_paper_positions_and_double_start_is_refused(monkeypatch):
    async def scenario():
        engine = await _engine()
        monkeypatch.setattr(engine, "_run_trend_cycle", lambda: asyncio.sleep(0))
        settings = {"paper_trading_enabled": True, "paper_balance": 10_000.0, "max_drawdown_percent": 50}
        assert sorted(await asyncio.gather(engine.start(settings), engine.start(settings))) == [False, True]
        await engine._rebalance_to({BTC: 0.5, ETH: 0.3}, "x", 0.2)
        await engine.stop(close_positions=False)
        assert not engine.active_positions and len(await _rows("open")) == 2

        async with AsyncSessionLocal() as session:
            balance = (await session.get(BotSettings, 1)).paper_balance
        restarted = TradingEngine()
        restarted.market_prices = {BTC: 100.0, ETH: 10.0}
        monkeypatch.setattr(restarted, "_run_trend_cycle", lambda: asyncio.sleep(0))
        await restarted.start({**settings, "paper_balance": balance})
        assert set(restarted.active_positions) == {BTC, ETH}
        assert restarted._compute_portfolio_value() == pytest.approx(10_000)
        await restarted.stop()                                         # the Stop button still sells
        assert not await _rows("open")
    asyncio.run(scenario())


class FakeExchange:
    """Fills market sells after a short wait, `step` coins at the finest."""
    def __init__(self, filled=None):
        self.filled, self.orders = filled, 0

    async def create_market_order(self, symbol, side, quantity):
        self.orders += 1
        await asyncio.sleep(0.01)
        return {"average": 100.0, "filled": self.filled if self.filled is not None else round(quantity - 0.0005, 3)}


async def _real_position(exchange):
    engine = await _engine()
    await engine._rebalance_to({BTC: 0.01}, "x", 0.2)                  # 1 coin, below the split-order size
    engine._cached_live_balance = 100_000.0
    engine.paper_trading, engine.exchange = False, exchange
    engine.active_positions[BTC].quantity = 0.99990
    return engine


def test_real_sell_is_sent_once_and_ignores_rounding_dust():
    async def scenario():
        exchange = FakeExchange()
        engine = await _real_position(exchange)
        await asyncio.gather(*[engine._close_position(BTC, 100.0, "stop_loss") for _ in range(3)])
        assert exchange.orders == 1 and not engine.active_positions and not await _rows("open")
    asyncio.run(scenario())


def test_real_sell_that_did_not_fill_keeps_the_position():
    async def scenario():
        engine = await _real_position(FakeExchange(filled=0))
        await engine._close_position(BTC, 100.0, "stop_loss")
        assert BTC in engine.active_positions and len(await _rows("open")) == 1
        assert not engine._closing                                     # the next check may try again
    asyncio.run(scenario())


def test_backtest_helpers_end_with_the_server():
    from engine.backtester import BacktestJobManager
    BacktestJobManager._ensure_pool()
    busy = BacktestJobManager._executor.submit(time.sleep, 60)
    while not busy.running():
        time.sleep(0.05)
    workers = list(BacktestJobManager._executor._processes.values())
    started = time.monotonic()
    BacktestJobManager.shutdown()
    for worker in workers:
        worker.join(5)
    assert time.monotonic() - started < 10 and not any(w.is_alive() for w in workers)
    assert BacktestJobManager._executor is None                        # the next backtest starts a new pool
