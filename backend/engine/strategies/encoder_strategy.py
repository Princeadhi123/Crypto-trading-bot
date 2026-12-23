"""
Encoder Filter: a small Transformer encoder that scales trend positions down.

Combines two published ideas:
- "Trading with the Momentum Transformer" (Wood et al., 2021): train attention
  directly on the Sharpe ratio after costs instead of on price forecasts.
- Cross-asset attention, as in CryptoGAT (arXiv 2606.27670, 2026): let every
  coin look at the others before deciding.

Each coin's last 60 days of features are cut into 12 patches of 5 days. Two
encoder layers read the patches, a third attends across coins, and a sigmoid
gives a gate between 0 and 1 that multiplies the coin's Donchian Ensemble
score. The network can cut a trend position but never open one.

A first version set positions on its own, without the trend rule. It lost money
in every test period (see research/README.md), so it was replaced.

Training happens offline (`python -m research.train_encoder`). Weights are
stored per test year: encoder_2025.npz only saw data from before 2025. Each
date is scored with its own year's model, so backtests stay out of sample. The
exception is the time before the first model (2020): too little history exists to
train an earlier one, so that model also scores the days it learned from, and
`unseen_since` lets the backtester say so.
Inference is plain NumPy; the bot does not need PyTorch.
"""
from functools import lru_cache
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

from .donchian_strategy import donchian_score
from .portfolio_strategy import (Panel, PortfolioStrategy, panel_from_frames, size_positions,
                                 universe_mask)

WEIGHTS_DIR = Path(__file__).resolve().parents[1] / "model_weights"
SEQ_DAYS, PATCH_DAYS, HEADS = 60, 5, 4
GATE_BIAS = 2.0          # an untrained gate starts near 0.9: keep the trend rule's position
FEATURES = ("ret_1", "ret_5", "ret_20", "ret_60", "ret_120", "vol_ratio", "donchian", "sma200_gap",
            "volume_trend", "btc_ret_1", "btc_ret_20", "breadth")


def build_features(panel: Panel) -> np.ndarray:
    """[days, coins, features], each value known at that day's close."""
    close, volume = panel["close"], panel["quote_volume"]
    returns = close.pct_change(fill_method=None)
    daily_vol = returns.ewm(span=60, min_periods=30).std().clip(lower=1e-3)

    def scaled(days: int) -> pd.DataFrame:
        return close.pct_change(days, fill_method=None) / (daily_vol * np.sqrt(days))

    log_volume = np.log(volume.where(volume > 0))
    market = "BTC/USDT" if "BTC/USDT" in close else close.columns[0]
    sma100 = close.rolling(100).mean()
    breadth = ((close > sma100).sum(axis=1) / sma100.notna().sum(axis=1).clip(lower=1)) * 2 - 1

    def broadcast(series: pd.Series) -> pd.DataFrame:
        return pd.DataFrame(np.repeat(series.to_numpy()[:, None], close.shape[1], axis=1), close.index, close.columns)

    columns = {
        **{f"ret_{d}": scaled(d) for d in (1, 5, 20, 60, 120)},
        "vol_ratio": np.log(returns.rolling(20).std() / returns.rolling(90).std()),
        "donchian": donchian_score(close) * 2 - 1,
        "sma200_gap": (close / close.rolling(200).mean() - 1) / (daily_vol * np.sqrt(200)),
        "volume_trend": log_volume.rolling(20).mean() - log_volume.rolling(120).mean(),
        "btc_ret_1": broadcast(scaled(1)[market]),
        "btc_ret_20": broadcast(scaled(20)[market]),
        "breadth": broadcast(breadth),
    }
    stacked = np.stack([columns[name].to_numpy(dtype=float) for name in FEATURES], axis=-1)
    return np.clip(np.nan_to_num(stacked, nan=0.0, posinf=5.0, neginf=-5.0), -5, 5).astype(np.float32)


# ── NumPy forward pass (mirrors research/train_encoder.py) ───────────────
def _layer_norm(x, p, name):
    mean = x.mean(-1, keepdims=True)
    return (x - mean) / np.sqrt(x.var(-1, keepdims=True) + 1e-5) * p[f"{name}.weight"] + p[f"{name}.bias"]


def _linear(x, p, name):
    return x @ p[f"{name}.weight"].T + p[f"{name}.bias"]


def _block(x, p, name):
    h = _layer_norm(x, p, f"{name}.norm1")
    b, n, d = h.shape
    q, k, v = np.split(_linear(h, p, f"{name}.qkv"), 3, axis=-1)
    q, k, v = (a.reshape(b, n, HEADS, d // HEADS).transpose(0, 2, 1, 3) for a in (q, k, v))
    scores = q @ k.transpose(0, 1, 3, 2) / np.sqrt(d // HEADS)
    scores = np.exp(scores - scores.max(-1, keepdims=True))
    mixed = (scores / scores.sum(-1, keepdims=True)) @ v
    x = x + _linear(mixed.transpose(0, 2, 1, 3).reshape(b, n, d), p, f"{name}.proj")
    h = np.maximum(_linear(_layer_norm(x, p, f"{name}.norm2"), p, f"{name}.fc1"), 0)
    return x + _linear(h, p, f"{name}.fc2")


def forward(params: dict, sequences: np.ndarray) -> np.ndarray:
    """sequences [coins, SEQ_DAYS, features] -> gates [coins] in (0, 1)."""
    coins = sequences.shape[0]
    x = _linear(sequences.reshape(coins, SEQ_DAYS // PATCH_DAYS, -1), params, "embed") + params["pos"]
    x = _block(_block(x, params, "time1"), params, "time2")
    across = _block(x[:, -1, :][None], params, "assets")[0]
    logits = _linear(_layer_norm(across, params, "norm"), params, "head")[:, 0]
    return 1 / (1 + np.exp(-(logits + GATE_BIAS)))


@lru_cache(maxsize=16)
def load_models(year: int) -> list[dict]:
    """Seed ensemble trained only on data from before `year`."""
    path = WEIGHTS_DIR / f"encoder_{year}.npz"
    if not path.exists():
        return []
    with np.load(path) as stored:
        seeds = sorted({key.split("/")[0] for key in stored.files})
        return [{key.split("/", 1)[1]: stored[key] for key in stored.files if key.startswith(f"{seed}/")}
                for seed in seeds]


def available_years() -> list[int]:
    return sorted(int(p.stem.split("_")[1]) for p in WEIGHTS_DIR.glob("encoder_*.npz"))


def models_for(year: int) -> list[dict]:
    """That year's model, or the newest older one until the yearly retrain is run.
    Dates before the first model use that first one, which was trained on them."""
    years = available_years()
    usable = [y for y in years if y <= year] or years[:1]
    return load_models(usable[-1]) if usable else []


class EncoderFilterStrategy(PortfolioStrategy):
    def __init__(self, risk_scale: Optional[float] = None, top_n: int = 20):
        super().__init__("Encoder Filter", risk_scale)
        self.top_n = top_n

    def unseen_since(self) -> pd.Timestamp:
        return pd.Timestamp(f"{(available_years() or [2100])[0]}-01-01")

    def scores(self, panel: Panel, mask: pd.DataFrame, last_only: bool = False) -> pd.DataFrame:
        """Donchian score times the gate."""
        trend = donchian_score(panel["close"])
        features = build_features(panel)
        members = mask.to_numpy()
        out = np.zeros(members.shape)
        days = range(len(members) - 1, len(members)) if last_only else range(len(members))
        for t in days:
            coins = np.flatnonzero(members[t])
            models = models_for(mask.index[t].year) if len(coins) and t + 1 >= SEQ_DAYS else []
            if models:
                sequences = features[t - SEQ_DAYS + 1:t + 1, coins].transpose(1, 0, 2)
                out[t, coins] = np.mean([forward(m, sequences) for m in models], axis=0)
        return pd.DataFrame(out, index=mask.index, columns=mask.columns) * trend

    def weights_history(self, panel: Panel) -> pd.DataFrame:
        mask = universe_mask(panel, self.top_n)
        return size_positions(self.scores(panel, mask), panel, mask, self.risk_scale)

    def target_weights(self, frames: dict[str, pd.DataFrame]) -> dict[str, float]:
        panel = panel_from_frames(frames)
        mask = universe_mask(panel, self.top_n)
        weights = size_positions(self.scores(panel, mask, last_only=True), panel, mask, self.risk_scale)
        return {s: float(w) for s, w in weights.iloc[-1].items()}
