import asyncio
import sqlite3
import time

from sqlalchemy import text

from models import database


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
