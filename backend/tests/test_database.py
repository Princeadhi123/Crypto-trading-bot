import asyncio
import sqlite3
import time

from sqlalchemy import text

from models import database
from tests.helpers import BTC, ETH, load_engine, rows

# The tables as version 2.0 made them. Newer versions must go on with such a file
VERSION_2_0 = """
CREATE TABLE trades (id INTEGER NOT NULL, symbol VARCHAR(20) NOT NULL, side VARCHAR(10) NOT NULL, strategy TEXT NOT NULL,
    entry_price FLOAT NOT NULL, exit_price FLOAT, quantity FLOAT NOT NULL, profit_loss FLOAT, profit_loss_percent FLOAT,
    stop_loss_price FLOAT, take_profit_price FLOAT, status VARCHAR(20) NOT NULL, is_paper_trade BOOLEAN NOT NULL,
    opened_at DATETIME NOT NULL, closed_at DATETIME, notes TEXT, signal_features TEXT, exit_reason VARCHAR(30), PRIMARY KEY (id));
CREATE TABLE bot_settings (id INTEGER NOT NULL, is_running BOOLEAN NOT NULL, paper_trading_enabled BOOLEAN NOT NULL,
    paper_balance FLOAT NOT NULL, max_portfolio_risk_percent FLOAT NOT NULL, max_drawdown_percent FLOAT NOT NULL,
    default_stop_loss_percent FLOAT NOT NULL, default_take_profit_percent FLOAT NOT NULL, max_concurrent_positions INTEGER NOT NULL,
    active_strategies TEXT NOT NULL, active_symbols TEXT NOT NULL, hft_mode BOOLEAN NOT NULL, updated_at DATETIME NOT NULL,
    PRIMARY KEY (id));
CREATE TABLE paused_strategies (id VARCHAR(30) NOT NULL, PRIMARY KEY (id));
INSERT INTO bot_settings VALUES (1, 1, 1, 8000.0, 2.0, 50.0, 2.0, 4.0, 5, 'btc_trend,donchian', 'BTC/USDT,ETH/USDT', 0, '2026-12-23 17:17:00');
INSERT INTO trades VALUES
    (1, 'BTC/USDT', 'BUY', 'A', 100.0, NULL, 10.0, NULL, NULL, 75.0, NULL, 'open', 1, '2026-12-23 17:17:00', NULL, 'gAAAA', NULL, NULL),
    (2, 'ETH/USDT', 'BUY', 'A', 10.0, 11.0, 100.0, 97.9, 9.79, 7.5, NULL, 'closed', 1, '2026-12-23 17:17:00', '2026-12-24 00:00:00', 'gAAAA', NULL, 'rebalance');
"""


def test_an_account_of_the_previous_version_goes_on():
    async def run():
        async with database.engine.begin() as connection:
            await connection.run_sync(database.Base.metadata.drop_all)
            for statement in VERSION_2_0.split(";")[:-1]:
                await connection.execute(text(statement))
        try:
            await database.init_database()
            engine = await load_engine({BTC: 110.0, ETH: 10.0})
            assert engine.resume_after_restart and engine.active_strategy_names == ["btc_trend", "donchian"]
            assert engine.portfolio_value() == 8_000 + 1_100 and engine.overview()["realized_pnl"] == 97.9
            assert await engine._rebalance_to({ETH: 0.5}, "B") and await engine._sell(BTC, "manual_close")
            assert [(t.symbol, t.strategy) for t in await rows("open")] == [(ETH, "B")]
            assert (await load_engine()).risk_manager.peak_portfolio_value == 9_100
        finally:
            async with database.engine.begin() as connection:
                await connection.run_sync(database.Base.metadata.drop_all)
            await database.init_database()
            await database.engine.dispose()
    asyncio.run(run())


def test_pages_can_read_while_the_bot_saves():
    """Fifteen purchases in a row once locked the database for more than 5 seconds, and page requests failed."""
    async def run():
        await database.init_database()
        saving = sqlite3.connect(database.engine.url.database, isolation_level=None)
        try:
            saving.execute("BEGIN EXCLUSIVE")                 # as at the end of a save
            async with database.AsyncSessionLocal() as session:
                started = time.monotonic()
                await session.execute(text("SELECT count(*) FROM trades"))
                assert time.monotonic() - started < 2
                assert (await session.execute(text("PRAGMA busy_timeout"))).scalar() == database.LOCK_WAIT_MS
        finally:
            saving.close()
        await database.engine.dispose()
    asyncio.run(run())
