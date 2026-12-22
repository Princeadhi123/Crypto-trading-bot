import asyncio
import json
import logging
import os
import sys
import time
from contextlib import asynccontextmanager
from typing import Optional, Set

import ccxt.async_support as ccxt

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from api.routes import resume_after_restart, router
from api.auth import WS_PROTOCOL, websocket_expiry, ws_connection_acquire, ws_connection_release, _limiter
from api.auth_routes import router as auth_router
from models.database import init_database
from engine import price_feed
from engine.backtester import BacktestJobManager
from engine.trading_engine import trading_engine

load_dotenv()
os.umask(0o077)        # the database and other files the bot writes are private to its user

if os.name == "nt":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# Default GIL switch interval (5ms) lets CPU-heavy background jobs (e.g. the
# backtest engine running in a thread-pool executor) hog the interpreter long
# enough to visibly stall the main event loop's API requests. Lowering this
# makes the scheduler check in far more often, keeping the API responsive.
sys.setswitchinterval(0.001)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


class WebSocketConnectionManager:
    def __init__(self):
        self.active_connections: Set[WebSocket] = set()

    async def connect(self, websocket: WebSocket):
        offered = websocket.scope.get("subprotocols") or []
        await websocket.accept(subprotocol=WS_PROTOCOL if WS_PROTOCOL in offered else None)
        self.active_connections.add(websocket)
        logger.info("WebSocket connected. Total connections: %d", len(self.active_connections))

    def disconnect(self, websocket: WebSocket):
        self.active_connections.discard(websocket)
        logger.info("WebSocket disconnected. Total connections: %d", len(self.active_connections))

    async def broadcast(self, event_type: str, data: dict):
        if not self.active_connections:
            return
        message = json.dumps({"event": event_type, "data": data})
        disconnected = set()
        for connection in self.active_connections.copy():
            try:
                await connection.send_text(message)
            except Exception:
                disconnected.add(connection)
        for connection in disconnected:
            self.disconnect(connection)


connection_manager = WebSocketConnectionManager()


async def broadcast_event(event_type: str, data: dict):
    await connection_manager.broadcast(event_type, data)


async def _live_price_refresh_loop():
    """Keeps market prices current, even when the bot is stopped (engine/price_feed.py)."""
    public_exchange = ccxt.binance({"enableRateLimit": True, "options": {"defaultType": "spot"}})
    try:
        await price_feed.run(public_exchange, trading_engine.market_prices, trading_engine.price_symbols)
    finally:
        try:
            await public_exchange.close()
        except Exception:
            pass
        logger.info("Live price refresh loop stopped")


@asynccontextmanager
async def application_lifespan(app: FastAPI):
    logger.info("Initializing database...")
    await init_database()
    trading_engine.set_broadcast_callback(broadcast_event)
    
    # Load paper balance from DB so dashboard shows correct value before bot starts
    await trading_engine.load_initial_balance()

    exchange_name = os.getenv("EXCHANGE_NAME", "binance")
    api_key = os.getenv("API_KEY", "")
    api_secret = os.getenv("API_SECRET", "")
    if api_key and api_secret:
        await trading_engine.initialize_exchange(exchange_name, api_key, api_secret)

    price_task = asyncio.create_task(_live_price_refresh_loop())

    async def _rate_limiter_eviction_loop():
        """Purge stale rate limiter buckets every 5 minutes to prevent unbounded memory growth."""
        while True:
            await asyncio.sleep(300)
            _limiter.evict_old()

    eviction_task = asyncio.create_task(_rate_limiter_eviction_loop())
    await resume_after_restart()
    logger.info("Trading Bot API started")
    yield
    price_task.cancel()
    eviction_task.cancel()
    BacktestJobManager.shutdown()
    logger.info("Shutting down trading engine...")
    # Paper positions stay open and are picked up at the next start. Real positions are
    # sold as before, so real money is never left without a running stop-loss.
    await trading_engine.stop(close_positions=not trading_engine.paper_trading)


_enable_docs = os.getenv("ENABLE_DOCS", "false").strip().lower() == "true"

# Maximum request body size (bytes) — prevents memory exhaustion via large POST/PUT payloads
_MAX_BODY_BYTES = 64 * 1024  # 64 KB is ample for any settings payload


class _BodySizeLimit:
    """Reads at most _MAX_BODY_BYTES, also when the client sends no Content-Length."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        messages, size = [], 0
        while True:
            message = await receive()
            messages.append(message)
            size += len(message.get("body", b""))
            if size > _MAX_BODY_BYTES:
                await JSONResponse(status_code=413, content={"detail": "Request body too large"})(scope, receive, send)
                return
            if not message.get("more_body"):
                break

        async def replay():
            return messages.pop(0) if messages else await receive()

        await self.app(scope, replay, send)


class _SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach security headers to every HTTP response."""
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response


app = FastAPI(
    title="Crypto Trading Bot API",
    description="Automated high-frequency cryptocurrency trading bot with risk management",
    version="1.0.0",
    lifespan=application_lifespan,
    # Disable interactive docs unless explicitly enabled via ENABLE_DOCS=true
    docs_url="/docs" if _enable_docs else None,
    redoc_url="/redoc" if _enable_docs else None,
    openapi_url="/openapi.json" if _enable_docs else None,
)


@app.exception_handler(Exception)
async def _generic_error_handler(request: Request, exc: Exception):
    """Catch-all: never leak Python tracebacks or internal details to the client."""
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


app.add_middleware(_SecurityHeadersMiddleware)
app.add_middleware(_BodySizeLimit)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173", "https://localhost:5173",
        "http://localhost:3000", "https://localhost:3000",
        "http://127.0.0.1:5173", "https://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)

app.include_router(router, prefix="/api")
app.include_router(auth_router, prefix="/api")


# Maximum size of an incoming WebSocket message (bytes) — prevents memory exhaustion
_WS_MAX_MESSAGE_BYTES = 1024  # 1 KB is ample for a ping


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    client_ip = websocket.client.host if websocket.client else "unknown"

    expires_at = websocket_expiry(websocket)
    if expires_at is None:
        await websocket.close(code=4001)
        logger.warning("WebSocket rejected: not logged in, from %s", client_ip)
        return

    if not ws_connection_acquire(client_ip):
        await websocket.close(code=4008)
        logger.warning("WebSocket rejected: connection limit reached for %s", client_ip)
        return

    try:
        await connection_manager.connect(websocket)
        while True:
            remaining = expires_at - time.time()
            data = await asyncio.wait_for(websocket.receive_text(), None if remaining == float("inf") else remaining)
            try:
                message = json.loads(data)
            except ValueError:
                continue
            if isinstance(message, dict) and message.get("action") == "ping":
                await websocket.send_text(json.dumps({"event": "pong", "data": {}}))
    except asyncio.TimeoutError:
        await websocket.close(code=4001)          # the login has expired
    except WebSocketDisconnect:
        pass
    finally:
        connection_manager.disconnect(websocket)
        ws_connection_release(client_ip)


@app.get("/health")
async def health_check():
    # Only expose a minimal liveness signal — no internal state
    return {"status": "ok"}


if __name__ == "__main__":
    _host = os.getenv("HOST", "127.0.0.1")
    _port = int(os.getenv("PORT", "8000"))
    # reload=True is for development only — set RELOAD=false to disable
    _reload = os.getenv("RELOAD", "false").strip().lower() == "true"
    _ssl_certfile = os.getenv("SSL_CERTFILE", "").strip() or None
    _ssl_keyfile = os.getenv("SSL_KEYFILE", "").strip() or None
    _ssl_kwargs = {}
    if _ssl_certfile and _ssl_keyfile:
        _ssl_kwargs = {"ssl_certfile": _ssl_certfile, "ssl_keyfile": _ssl_keyfile}
        logger.info("SSL enabled: %s", _ssl_certfile)
    uvicorn.run("main:app", host=_host, port=_port, reload=_reload, server_header=False,
                ws_max_size=_WS_MAX_MESSAGE_BYTES, **_ssl_kwargs)
