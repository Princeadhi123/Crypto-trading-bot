from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy import event, String, Float, DateTime, Boolean, Integer, Text
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
import os
from dotenv import load_dotenv

load_dotenv()


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./data/trading_bot.db")

engine = create_async_engine(DATABASE_URL, echo=False)
LOCK_WAIT_MS = 30_000       # the default of 5 seconds was too short while many trades were saved


@event.listens_for(engine.sync_engine, "connect")
def _let_pages_read_during_saves(connection, _record):
    """With a write-ahead log, reading never waits for a save. Two saves at once still take turns."""
    if engine.dialect.name != "sqlite":
        return
    cursor = connection.cursor()
    cursor.execute(f"PRAGMA busy_timeout={LOCK_WAIT_MS}")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.close()


AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class TradeRecord(Base):
    __tablename__ = "trades"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(20))
    side: Mapped[str] = mapped_column(String(10))
    strategy: Mapped[str] = mapped_column(Text)
    entry_price: Mapped[float] = mapped_column(Float)
    exit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    quantity: Mapped[float] = mapped_column(Float)
    profit_loss: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    profit_loss_percent: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    stop_loss_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="open")
    is_paper_trade: Mapped[bool] = mapped_column(Boolean, default=True)
    opened_at: Mapped[datetime] = mapped_column(DateTime)                      # all times are UTC
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    exit_reason: Mapped[Optional[str]] = mapped_column(String(30), nullable=True)


class BotSettings(Base):
    """One row (id 1): the settings, and the free virtual cash."""
    __tablename__ = "bot_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    is_running: Mapped[bool] = mapped_column(Boolean, default=False)
    paper_trading_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    paper_balance: Mapped[float] = mapped_column(Float, default=10000.0)
    max_drawdown_percent: Mapped[float] = mapped_column(Float, default=50.0)
    active_strategies: Mapped[str] = mapped_column(Text, default="btc_trend")
    # Without effect: settings of removed features. Existing databases need a value in these columns
    max_portfolio_risk_percent: Mapped[float] = mapped_column(Float, default=0.0)
    default_stop_loss_percent: Mapped[float] = mapped_column(Float, default=0.0)
    default_take_profit_percent: Mapped[float] = mapped_column(Float, default=0.0)
    max_concurrent_positions: Mapped[int] = mapped_column(Integer, default=0)
    active_symbols: Mapped[str] = mapped_column(Text, default="")
    hft_mode: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc))


class PausedStrategy(Base):
    """Strategies switched off on the Strategies page, so a restart does not switch them on again."""
    __tablename__ = "paused_strategies"

    id: Mapped[str] = mapped_column(String(30), primary_key=True)


class RiskState(Base):
    """The highest account value so far, so a restart does not forget the drawdown limit."""
    __tablename__ = "risk_state"

    is_paper_trade: Mapped[bool] = mapped_column(Boolean, primary_key=True)
    peak_portfolio_value: Mapped[float] = mapped_column(Float)
    circuit_breaker_active: Mapped[bool] = mapped_column(Boolean, default=False)


async def get_settings(session: AsyncSession) -> BotSettings:
    """The settings, created with their default values the first time."""
    settings = await session.get(BotSettings, 1)
    if settings is None:
        settings = BotSettings(id=1)
        session.add(settings)
        await session.commit()
    return settings


async def init_database():
    if engine.dialect.name == "sqlite":
        Path(engine.url.database).parent.mkdir(exist_ok=True)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


async def get_db_session():
    async with AsyncSessionLocal() as session:
        yield session
