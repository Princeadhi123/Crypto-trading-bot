"""Benchmark only: weekly 5-day forecasts from Kronos-small, an open-weight candlestick
decoder. Result: no skill on crypto (see README.md), so the bot does not use it.

Needs PyTorch, einops and a clone of github.com/shiyu-coder/Kronos. Run from backend/:

    python -m research.kronos_benchmark <kronos_clone> <output_folder> [shard shards]
    python -m research.evaluate --kronos <output_folder>

Forecasts start in July 2024 because Kronos was trained on data up to June 2024.
"""
import json
import sys
from pathlib import Path

import pandas as pd

from engine.strategies.portfolio_strategy import universe_mask
from research.data import load_panel

CONTEXT_DAYS, HORIZON, BATCH, SAMPLES = 128, 5, 16, 4


def main() -> None:
    sys.path.insert(0, sys.argv[1])
    import torch
    from model import Kronos, KronosPredictor, KronosTokenizer
    shard, shards = (int(a) for a in sys.argv[3:5]) if len(sys.argv) > 4 else (0, 1)
    torch.manual_seed(0)
    torch.set_num_threads(2)
    panel = load_panel()
    mask = universe_mask(panel, 10)
    predictor = KronosPredictor(Kronos.from_pretrained("NeoQuasar/Kronos-small").eval(),
                                KronosTokenizer.from_pretrained("NeoQuasar/Kronos-Tokenizer-base").eval(),
                                device="cpu", max_context=512)
    jobs = [(d, s) for d in mask.loc["2024-07-01":].index if d.dayofweek == 6
            for s in mask.columns[mask.loc[d]]][shard::shards]
    forecasts = {}
    for i in range(0, len(jobs), BATCH):
        batch, frames, past, future = jobs[i:i + BATCH], [], [], []
        for date, symbol in batch:
            frame = pd.DataFrame({k: panel[k][symbol].loc[:date].tail(CONTEXT_DAYS) for k in ("open", "high", "low", "close")})
            frame["amount"] = panel["quote_volume"][symbol].loc[:date].tail(CONTEXT_DAYS)
            frame["volume"] = frame["amount"] / frame["close"]
            past.append(pd.Series(frame.index))
            future.append(pd.Series(pd.date_range(date + pd.Timedelta(days=1), periods=HORIZON)))
            frames.append(frame.reset_index(drop=True))
        results = predictor.predict_batch(frames, past, future, pred_len=HORIZON, T=1.0, top_p=0.9,
                                          sample_count=SAMPLES, verbose=False)
        for (date, symbol), result, frame in zip(batch, results, frames):
            forecasts[f"{date:%Y-%m-%d}|{symbol}"] = float(result["close"].mean() / frame["close"].iloc[-1] - 1)
    (Path(sys.argv[2]) / f"kronos_{shard}.json").write_text(json.dumps(forecasts))


if __name__ == "__main__":
    main()
