import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
# Never touch the real bot database, and never call the LLM from tests
os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{Path(tempfile.mkdtemp()).as_posix()}/test.db"
for name in ("SNOWFLAKE_ENV_FILE", "SNOWFLAKE_PAT", "SNOWFLAKE_ACCOUNT_HOST"):
    os.environ[name] = ""

import numpy as np
import pandas as pd
import pytest


@pytest.fixture(autouse=True)
def fast_and_offline(monkeypatch):
    def refuse():
        raise AssertionError("a test asked the real Binance")
    monkeypatch.setattr("engine.price_feed.public_binance", refuse)
    monkeypatch.setattr("engine.trading_engine.LOOP_SECONDS", 0.02)
    monkeypatch.setattr("engine.trading_engine.ERROR_PAUSE_SECONDS", 0.02)


@pytest.fixture(scope="session")
def panel():
    """Synthetic market: 12 coins with trends, one listed late, one delisted."""
    rng = np.random.default_rng(7)
    dates = pd.date_range("2023-01-01", periods=800, freq="D")
    symbols = [f"{c}/USDT" for c in ("BTC", "ETH", "SOL", "XRP", "ADA", "DOGE", "BNB", "LTC", "LINK", "DOT", "NEW", "DEAD")]
    drift = np.repeat(rng.normal(0, 0.006, (16, len(symbols))), 50, axis=0)
    close = pd.DataFrame(100 * np.exp(np.cumsum(drift + rng.normal(0, 0.03, drift.shape), axis=0)), dates, symbols)
    close.loc[:"2023-08-01", "NEW/USDT"] = np.nan
    close.loc["2024-10-01":, "DEAD/USDT"] = np.nan
    volume = pd.DataFrame(rng.lognormal(18, 0.5, close.shape), dates, symbols).where(close.notna())
    return {"open": close, "high": close * 1.02, "low": close * 0.98, "close": close, "quote_volume": volume}
