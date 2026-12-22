"""Local cache of the candle history, so research runs do not re-download it.

    python -m research.data            # download / refresh the cache
"""
import sys
from pathlib import Path

import pandas as pd

from engine.candles import download_universe

CACHE_DIR = Path(__file__).resolve().parent / "cache"


def refresh() -> None:
    CACHE_DIR.mkdir(exist_ok=True)
    for symbol, frame in download_universe().items():
        coin = symbol.split("/")[0]
        frame.to_parquet(CACHE_DIR / f"{coin}.parquet", index=False)
        print(f"{coin}: {len(frame)} {frame.timestamp.min():%Y-%m-%d} -> {frame.timestamp.max():%Y-%m-%d}")


def load_panel() -> dict[str, pd.DataFrame]:
    """{'open'|'high'|'low'|'close'|'quote_volume': DataFrame[date x symbol]}"""
    frames = {f"{p.stem}/USDT": pd.read_parquet(p).set_index("timestamp") for p in sorted(CACHE_DIR.glob("*.parquet"))}
    if not frames:
        sys.exit("No cached data: run `python -m research.data` first")
    return {field: pd.DataFrame({c: f[field] for c, f in frames.items()}).sort_index()
            for field in ("open", "high", "low", "close", "quote_volume")}


if __name__ == "__main__":
    refresh()
