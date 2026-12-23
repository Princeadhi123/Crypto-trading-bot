"""Walk-forward training of the Encoder Filter (needs PyTorch; the bot itself does not).

    python -m research.train_encoder --years 2020 2021 2022 2023 2024 2025 2026 --processes 5

For each test year the model is trained only on data from before 1 January of that year; the last
20% of that history picks the stopping epoch. One year takes about 1 to 4 minutes per seed.

The loss follows DeePM (arXiv 2601.05975): the negative Sharpe ratio of the resized trend portfolio
after half the trading costs, plus a soft minimum that makes the worst quarters count more. The model
starts as the plain trend rule, and PULL draws it back to it unless the data pays for a deviation.

This recipe replaced the first encoder in December 2026. It was picked from three designs on 2020-2023
and checked on 2024-2026 (research/README.md).
"""
import argparse
import copy
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import torch
from torch import nn

from engine.strategies.donchian_strategy import donchian_score
from engine.strategies.encoder_strategy import FEATURES, HEADS, MAX_SIZE, PATCH_DAYS, SEQ_DAYS, WEIGHTS_DIR, build_features
from engine.strategies.portfolio_strategy import BASE_VOL_TARGET, realized_vol, universe_mask
from research.data import load_panel

WIDTH, DROPOUT, SEEDS = 32, 0.3, 3
WINDOW, BATCH, EPOCHS, PATIENCE = 63, 8, 40, 8     # windows of a quarter, 8 per step
COST, COST_SHARE = 0.0015, 0.5                     # fee + slippage per unit traded, and how much of it the loss sees
WORST_WEIGHT, WORST_TEMPERATURE = 0.2, 0.5
PULL = 0.5
WARM_UP = 400                                      # first days of the price history, without full features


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
        self.select = nn.Parameter(torch.zeros(len(FEATURES)))      # how much each feature counts
        self.embed = nn.Linear(PATCH_DAYS * len(FEATURES), WIDTH)
        self.pos = nn.Parameter(torch.randn(SEQ_DAYS // PATCH_DAYS, WIDTH) * 0.02)
        self.time1, self.time2, self.assets = Block(), Block(), Block()
        self.rezero = nn.Parameter(torch.zeros(1))                  # the look across coins starts switched off
        self.norm, self.head = nn.LayerNorm(WIDTH), nn.Linear(WIDTH, 1)
        nn.init.zeros_(self.head.weight)
        nn.init.zeros_(self.head.bias)

    def forward(self, x, mask):
        """mask [days, coins]; x [mask.sum(), SEQ_DAYS, features], those coins only -> [days, coins]"""
        x = x * torch.softmax(self.select, 0) * len(self.select)
        h = self.time2(self.time1(self.embed(x.reshape(len(x), SEQ_DAYS // PATCH_DAYS, -1)) + self.pos))[:, -1]
        h = torch.zeros(*mask.shape, WIDTH).index_put(mask.nonzero(as_tuple=True), h)
        h = h + self.rezero * (self.assets(h, mask) - h)
        return MAX_SIZE * torch.sigmoid(self.head(self.norm(h))[..., 0] - np.log(MAX_SIZE - 1))


def profit(size, unit, next_return, cost_share):
    """[windows, days, coins] -> [windows, days], after costs"""
    weights = size * unit
    turnover = torch.cat([weights[:, :1] * 0, (weights[:, 1:] - weights[:, :-1]).abs()], 1).sum(-1)
    return (weights * next_return).sum(-1) - cost_share * COST * turnover


def sharpe(pnl):
    return pnl.mean(-1) / (pnl.std(-1) + 1e-4) * 365 ** 0.5


def training_data() -> dict:
    panel = load_panel()
    close, mask = panel["close"], universe_mask(panel, 20)
    # Weight of the plain trend rule; the encoder multiplies it
    unit = donchian_score(close) * (BASE_VOL_TARGET / realized_vol(close).clip(lower=0.10)).div(mask.sum(axis=1).clip(lower=1), axis=0)
    return {
        "dates": close.index, "mask": mask.to_numpy(), "features": build_features(panel, mask),
        "unit": (unit.fillna(0) * mask).to_numpy(np.float32),
        "next": close.pct_change(fill_method=None).shift(-1).clip(-1, 1).fillna(0).to_numpy(np.float32),
    }


def train(year: int, seed: int, data: dict) -> tuple[int, int, dict, str]:
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    rng, began = np.random.default_rng(seed), time.time()
    dates = data["dates"]
    usable = np.flatnonzero((dates < f"{year}-01-01") & data["mask"].any(1) & (np.arange(len(dates)) >= WARM_UP))
    usable = usable[:-1]                                   # last label would reach into the test year
    split = int(len(usable) * 0.8)
    fit, val = usable[:split], usable[split + 5:]
    windows = np.lib.stride_tricks.sliding_window_view(data["features"], SEQ_DAYS, axis=0)

    def batch(days):
        coins = np.flatnonzero(data["mask"][days].any(0))
        pick = np.ix_(days, coins)
        day, coin = np.nonzero(data["mask"][pick])
        x = windows[days[day] - SEQ_DAYS + 1, coins[coin]].transpose(0, 2, 1)
        return [torch.from_numpy(np.ascontiguousarray(a)) for a in (x, data["mask"][pick], data["unit"][pick], data["next"][pick])]

    model = Encoder()
    optimiser = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-2)
    x_val, mask_val, unit_val, next_val = batch(val)
    best, best_state, best_epoch, smooth = -np.inf, copy.deepcopy(model.state_dict()), 0, None
    for epoch in range(EPOCHS):
        model.train()
        starts = rng.permutation(np.arange(rng.integers(WINDOW), len(fit) - WINDOW + 1, WINDOW))
        for i in range(0, len(starts), BATCH):
            chosen = starts[i:i + BATCH]
            if len(chosen) < 2:
                continue
            x, mask, unit, nxt = batch(np.concatenate([fit[s:s + WINDOW] for s in chosen]))
            size = model(x, mask)
            pnl = profit(*(a.view(len(chosen), WINDOW, -1) for a in (size, unit, nxt)), COST_SHARE)
            worst = WORST_TEMPERATURE * torch.logsumexp(-sharpe(pnl) / WORST_TEMPERATURE, 0)
            distance = ((size - 1)[(unit > 0) & mask] ** 2).mean()
            loss = -sharpe(pnl.reshape(-1)) + WORST_WEIGHT * worst + PULL * distance
            optimiser.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimiser.step()
        model.eval()
        with torch.no_grad():
            score = float(sharpe(profit(model(x_val, mask_val)[None], unit_val[None], next_val[None], 1.0))[0])
        smooth = score if smooth is None else 0.45 * score + 0.55 * smooth
        if smooth > best + 1e-3:
            best, best_state, best_epoch = smooth, copy.deepcopy(model.state_dict()), epoch
        elif epoch - best_epoch >= PATIENCE:
            break
    plain = float(sharpe(profit(torch.ones_like(unit_val)[None], unit_val[None], next_val[None], 1.0))[0])
    return year, seed, {k: v.numpy() for k, v in best_state.items()}, (
        f"{year} seed {seed}: validation Sharpe {best:.2f} (plain rule {plain:.2f}) at epoch {best_epoch} "
        f"({time.time() - began:.0f}s)")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--years", type=int, nargs="+", required=True)
    parser.add_argument("--processes", type=int, default=4)
    args = parser.parse_args()
    data = training_data()
    WEIGHTS_DIR.mkdir(exist_ok=True)
    with ProcessPoolExecutor(args.processes) as pool:
        jobs = [pool.submit(train, year, seed, data) for year in args.years for seed in range(SEEDS)]
        stored: dict[int, dict] = {}
        for job in jobs:
            year, seed, state, line = job.result()
            print(line, flush=True)
            stored.setdefault(year, {}).update({f"s{seed}/{k}": v for k, v in state.items()})
            if seed == SEEDS - 1:
                np.savez_compressed(WEIGHTS_DIR / f"encoder_{year}.npz", **stored[year])


if __name__ == "__main__":
    main()
