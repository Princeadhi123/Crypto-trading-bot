"""The server: the dashboard's API, the live prices and the trading engine in one process."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from api import auth, auth_routes, routes
from engine import price_feed
from engine.backtester import backtest_manager
from engine.trading_engine import trading_engine
from models.database import init_database

load_dotenv()
os.umask(0o077)        # the database and other files the bot writes are private to its user

if os.name == "nt":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

RESUME_RETRY_SECONDS = 60
MAX_BODY_BYTES = 64 * 1024


async def _keep_prices_current() -> None:
    """Also while the bot is stopped: the dashboard shows them."""
    exchange = price_feed.public_binance()
    try:
        await price_feed.run(exchange, trading_engine.market_prices, trading_engine.price_symbols)
    finally:
        await exchange.close()


async def _resume_trading() -> None:
    """Load the account, and go on trading if the bot was running before the restart."""
    while True:
        try:
            await trading_engine.start(after_restart=True)
            return
        except Exception:
            logger.exception("Could not load the account, trying again in %d s", RESUME_RETRY_SECONDS)
            await asyncio.sleep(RESUME_RETRY_SECONDS)


async def _clean_rate_limiter() -> None:
    while True:
        await asyncio.sleep(300)
        auth.limiter.evict_old()


@asynccontextmanager
async def application_lifespan(_app: FastAPI):
    await init_database()
    api_key, api_secret = os.getenv("API_KEY"), os.getenv("API_SECRET")
    if api_key and api_secret:
        trading_engine.connect_exchange(os.getenv("EXCHANGE_NAME", "binance"), api_key, api_secret)
    tasks = [asyncio.create_task(work()) for work in (_keep_prices_current, _resume_trading, _clean_rate_limiter)]
    logger.info("Server started")
    yield
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    backtest_manager.shutdown()
    # Paper positions are kept for the next start. Real ones are sold, because nobody would
    # watch their emergency stop while the server is off
    await trading_engine.stop(close_positions=not trading_engine.paper_trading)
    await trading_engine.close_connections()


class BodySizeLimit:
    """Reads at most MAX_BODY_BYTES, also when the client sends no Content-Length."""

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
            if size > MAX_BODY_BYTES:
                await JSONResponse(status_code=413, content={"detail": "Request body too large"})(scope, receive, send)
                return
            if not message.get("more_body"):
                break

        async def replay():
            return messages.pop(0) if messages else await receive()

        await self.app(scope, replay, send)


class SecurityHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response


docs = os.getenv("ENABLE_DOCS", "false").strip().lower() == "true"
app = FastAPI(
    title="Crypto Trading Bot API",
    version="2.1.0",
    lifespan=application_lifespan,
    docs_url="/docs" if docs else None,
    redoc_url="/redoc" if docs else None,
    openapi_url="/openapi.json" if docs else None,
)


@app.exception_handler(Exception)
async def _unexpected_error(request: Request, _exc: Exception):
    """Internal details only go to the log."""
    logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.exception_handler(RequestValidationError)
async def _invalid_request(_request: Request, exc: RequestValidationError):
    """Without the rejected values: they can be a password, or something JSON cannot express (NaN)."""
    return JSONResponse(status_code=422, content={"detail": [
        {"type": error["type"], "loc": error["loc"], "msg": error["msg"]} for error in exc.errors()]})


app.add_middleware(SecurityHeaders)
app.add_middleware(BodySizeLimit)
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
app.include_router(routes.router, prefix="/api")
app.include_router(auth_routes.router, prefix="/api")


@app.get("/health")
async def health_check():
    return {"status": "ok"}


if __name__ == "__main__":
    certificate = {name: os.getenv(name.upper(), "").strip() for name in ("ssl_certfile", "ssl_keyfile")}
    uvicorn.run(
        "main:app",
        host=os.getenv("HOST", "127.0.0.1"),
        port=int(os.getenv("PORT", "8000")),
        reload=os.getenv("RELOAD", "false").strip().lower() == "true",
        server_header=False,
        access_log=False,           # Nginx keeps one, and an open dashboard asks every second
        ws="none",
        **(certificate if all(certificate.values()) else {}),
    )
