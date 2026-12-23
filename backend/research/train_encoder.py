"""Walk-forward training of the Encoder Filter (needs PyTorch; the bot itself does not).

    python -m research.train_encoder --years 2020 2021 2022 2023 2024 2025 2026

For each test year the model is trained only on data from before 1 January of
that year; the last 20% of that history picks the stopping epoch. The loss is
the negative Sharpe ratio of the filtered trend portfolio after trading costs.
Settings were fixed up front; the switch from a standalone model to a filter was
judged on 2022-2023 only.
"""
import argparse
import copy
import time

import numpy as np
import torch
from torch import nn

from engine.strategies.donchian_strategy import donchian_score
from engine.strategies.encoder_strategy import FEATURES, GATE_BIAS, HEADS, PATCH_DAYS, SEQ_DAYS, WEIGHTS_DIR, build_features
from engine.strategies.portfolio_strategy import BASE_VOL_TARGET, realized_vol, universe_mask
from research.data import load_panel

WIDTH, DROPOUT, WINDOW, EPOCHS, PATIENCE, SEEDS = 32, 0.2, 42, 30, 7, 3
COST = 0.0015            # fee + slippage per unit traded
FIRST_DAY = "2018-10-01"


class Block(nn.Module):
    def __init__(self):
        super().__init__()
        self.norm1, self.norm2 = nn.LayerNorm(WIDTH), nn.LayerNorm(WIDTH)
        self.qkv, self.proj = nn.Linear(WIDTH, 3 * WIDTH), nn.Linear(WIDTH, WIDTH)
        self.fc1, self.fc2 = nn.Linear(WIDTH, 2 * WIDTH), nn.Linear(2 * WIDTH, WIDTH)
        self.drop = nn.Dropout(DROPOUT)

    def forward(self, x, mask=None):
        b, n, d = x.shape
        q, k, v = (a.reshape(b, n, HEADS, d // HEADS).transpose(1, 2) for a in self.qkv(self.norm1(x)).chunk(3, -1))
        attn = None if mask is None else mask[:, None, None, :]
        mixed = nn.functional.scaled_dot_product_attention(q, k, v, attn_mask=attn)
        x = x + self.drop(self.proj(mixed.transpose(1, 2).reshape(b, n, d)))
        return x + self.drop(self.fc2(torch.relu(self.fc1(self.norm2(x)))))


class Encoder(nn.Module):
    def __init__(self):
        super().__init__()
        self.embed = nn.Linear(PATCH_DAYS * len(FEATURES), WIDTH)
        self.pos = nn.Parameter(torch.randn(SEQ_DAYS // PATCH_DAYS, WIDTH) * 0.02)
        self.time1, self.time2, self.assets = Block(), Block(), Block()
        self.norm, self.head = nn.LayerNorm(WIDTH), nn.Linear(WIDTH, 1)

    def forward(self, x, mask):
        """x [days, coins, SEQ_DAYS, features], mask [days, coins] -> [days, coins]"""
        days, coins = mask.shape
        h = self.embed(x.reshape(days * coins, SEQ_DAYS // PATCH_DAYS, -1)) + self.pos
        h = self.time2(self.time1(h))[:, -1].reshape(days, coins, WIDTH)
        return torch.sigmoid(self.head(self.norm(self.assets(h, mask)))[..., 0] + GATE_BIAS) * mask


def neg_sharpe(gate, unit, next_return):
    weights = gate * unit
    turnover = torch.cat([weights[:1] * 0, (weights[1:] - weights[:-1]).abs()]).sum(-1)
    pnl = (weights * next_return).sum(-1) - COST * turnover
    return -pnl.mean() / (pnl.std() + 1e-6) * 365 ** 0.5


def train(year: int, seed: int, data: dict) -> tuple[dict, float, int]:
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    dates = data["dates"]
    usable = np.flatnonzero((dates >= FIRST_DAY) & (dates < f"{year}-01-01") & data["mask"].any(1))
    usable = usable[:-1]                                   # last label would reach into the test year
    split = int(len(usable) * 0.8)
    fit, val = usable[:split], usable[split + 5:]

    def batch(days):
        coins = np.flatnonzero(data["mask"][days].any(0))
        x = np.stack([data["features"][d - SEQ_DAYS + 1:d + 1][:, coins] for d in days]).transpose(0, 2, 1, 3)
        pick = np.ix_(days, coins)
        return [torch.from_numpy(a) for a in (x, data["mask"][pick], data["unit"][pick], data["next"][pick])]

    model = Encoder()
    optimiser = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-2)
    val_batch, best, best_state, best_epoch = batch(val), np.inf, None, 0
    for epoch in range(EPOCHS):
        model.train()
        offset = rng.integers(WINDOW)
        starts = np.arange(offset, len(fit) - WINDOW + 1, WINDOW)
        for s in rng.permutation(starts):
            x, mask, unit, nxt = batch(fit[s:s + WINDOW])
            loss = neg_sharpe(model(x, mask), unit, nxt)
            optimiser.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimiser.step()
        model.eval()
        with torch.no_grad():
            score = float(neg_sharpe(model(val_batch[0], val_batch[1]), *val_batch[2:]))
        if score < best:
            best, best_state, best_epoch = score, copy.deepcopy(model.state_dict()), epoch
        elif epoch - best_epoch >= PATIENCE:
            break
    return {k: v.numpy() for k, v in best_state.items()}, -best, best_epoch


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--years", type=int, nargs="+", required=True)
    parser.add_argument("--threads", type=int, default=2)
    args = parser.parse_args()
    torch.set_num_threads(args.threads)
    panel = load_panel()
    close, mask = panel["close"], universe_mask(panel, 20)
    # Weight of the plain trend rule; the gate multiplies it
    unit = donchian_score(close) * (BASE_VOL_TARGET / realized_vol(close).clip(lower=0.10)).div(mask.sum(axis=1).clip(lower=1), axis=0)
    data = {
        "dates": close.index, "mask": mask.to_numpy(), "features": build_features(panel),
        "unit": unit.fillna(0).to_numpy(np.float32),
        "next": close.pct_change(fill_method=None).shift(-1).clip(-1, 1).fillna(0).to_numpy(np.float32),
    }
    WEIGHTS_DIR.mkdir(exist_ok=True)
    for year in args.years:
        stored = {}
        for seed in range(SEEDS):
            began = time.time()
            state, val_sharpe, epoch = train(year, seed, data)
            stored.update({f"s{seed}/{k}": v for k, v in state.items()})
            print(f"{year} seed {seed}: validation Sharpe {val_sharpe:.2f} at epoch {epoch} "
                  f"({time.time() - began:.0f}s)", flush=True)
        np.savez_compressed(WEIGHTS_DIR / f"encoder_{year}.npz", **stored)


if __name__ == "__main__":
    main()
