# Strategy research, December 2026

[Explore these results interactively](https://princeadhi123.github.io/Crypto-trading-bot/)

Three ideas from recent research were built, tested on data they had not seen, and added to
the bot. **None beat the existing BTC+ETH Trend strategy, which stays the default.** The
Donchian Ensemble is profitable. The two neural ideas did not improve on it.

## Results after costs (0.10% fee + 0.05% slippage per trade)

Out of sample, 8 January 2024 to 21 December 2026:

| Strategy | Return | Per year | Sharpe | Max drawdown | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|
| BTC+ETH Trend (existing) | +78.6% | 21.7% | 0.86 | -28.9% | +32.5% | +19.6% | +12.6% |
| 1. Donchian Ensemble | +50.5% | 14.9% | 0.73 | -28.8% | +68.2% | -12.0% | +1.7% |
| 2. Encoder Filter | -1.6% | -0.6% | -0.02 | -17.2% | +7.0% | -8.5% | +0.4% |
| 3. LLM Overseer | +24.1% | 7.6% | 0.44 | -24.5% | +38.4% | -3.7% | -6.9% |
| (3 without the LLM) | +37.2% | 11.3% | 0.56 | -26.9% | +54.3% | -5.7% | -5.6% |
| Half existing, half Donchian | +64.7% | 18.4% | 0.85 | -24.6% | +48.8% | +3.0% | +7.4% |
| Hold Bitcoin | -4.1% | -1.4% | 0.21 | -65.0% | +97.4% | -6.3% | -48.2% |
| Hold the top 20 equally | -31.0% | -11.8% | 0.12 | -69.7% | +66.8% | -41.6% | -29.2% |

With doubled costs: existing +69.6%, Donchian +41.0%, LLM +15.3%, Encoder -8.3%.

Three years is a short test. The 90% confidence interval for Donchian minus existing Sharpe is
-0.84 to +0.52, so the gap between those two could be luck.

### Does the LLM do better in years it may know?

Llama 3.3 was trained on data up to December 2023, so it could have recognised earlier markets. It gained nothing from that:

| LLM Overseer | With the LLM | Same rules without it | Effect of the LLM per year (90% range) |
|---|---|---|---|
| 24 Dec 2018 to 2023 (may know) | +324% | +430% | -4.4% (-8.7 to -0.5) |
| 2024 to 22 Dec 2026 (cannot know) | +18% | +28% | -3.6% (-9.3 to +1.3) |
| All 8 years | +416% | +618% | |

The likely reason is that names, dates and prices are hidden, and that the model mostly cuts positions
(average multiplier 0.85), which costs return in rising markets.

### Since Bitcoin's first market price

18 July 2010 to 22 December 2026, $10,000 at the start, each trade limited to 10% of the coin's volume that day:

| Strategy | Growth | Max drawdown | Coins traded |
|---|---|---|---|
| Hold Bitcoin | x598,000 | -93% | 1 |
| BTC+ETH Trend | x28,000 | -49% | 2 |
| Donchian Ensemble | x129 | -36% | 61 |
| (LLM Overseer without the LLM) | x139 | -39% | |
| LLM Overseer | x77 | -39% | 42 |
| Encoder Filter | x5 | -17% | 60 |

Nobody could have earned this: all Bitcoin trading was about $4,600 a day in early 2011, and Mt. Gox, the largest
exchange, collapsed in 2014 with its customers' coins. All but BTC+ETH Trend stay in cash until March 2013, because they
need a market of $2 million a day. Prices before September 2018 are Coin Metrics daily closes for all 42 coins it priced
before September 2017, faded ones included. From October 2017 to August 2018 they match Binance (median gap 0.02 to 0.07%).

## The ideas

1. **Donchian Ensemble** (`donchian_strategy.py`), from
   [Catching Crypto Trends](https://concretumgroup.com/catching-crypto-trends-a-tactical-approach-for-bitcoin-and-altcoins/)
   (Zarattini, Pagani, Barbon, 2025). The paper reports a Sharpe of 1.57 for 2015 to early 2025.
   Here it is 1.3 for 2019-2023 and 0.73 for 2024-2026: weaker, as usual after publication.
2. **Encoder Filter** (`encoder_strategy.py`), from the
   [Momentum Transformer](https://arxiv.org/abs/2112.08534) and the cross-coin attention of
   [CryptoGAT](https://arxiv.org/abs/2606.27670). A first version that set positions on its own
   lost 36.1% in 2024-2026 (`results_round1.json`). It was redesigned once, as a filter on the
   trend rule. That stopped most of the losses but failed its check on 2022-2023 (+2.8% against
   +17.1% for plain Donchian), so tuning stopped there.
3. **LLM Overseer** (`llm_strategy.py`), an open-weight decoder model. Built around the finding
   that [LLM agents earn market exposure, not skill](https://arxiv.org/abs/2611.19530), so the
   trend rule trades and Llama 3.3 70B only scales it weekly. The advice cut returns.

**Also tested, not added:** [Kronos-small](https://github.com/shiyu-coder/Kronos), an open-weight
candlestick decoder. July 2024 to December 2026: -29.3%. Its 1,280 forecasts had no relation to what
happened next (rank correlation -0.002). This fits a study of
[seven frozen forecasting models](https://arxiv.org/abs/2612.03609) that all lost money on hourly Bitcoin.

## How the test avoids fooling itself

- **No look-ahead.** Weights for a day use candles up to that day and earn from the next one.
  A test hides the future and checks that past weights do not change.
- **Unseen data only.** Each year's encoder saw only earlier years. Llama 3.3 is tested from January
  2024, after its December 2023 training cutoff, with coin names, dates and prices hidden.
  The Backtesting Lab can also replay it back to 2013, but does not use those years to pick a winner.
- **Dead coins included.** LUNA, FTT and other failures are in the universe, picked monthly by volume.
- **Limits.** BTC+ETH Trend was picked after comparing several rules on this same history,
  so its own result may be flattering. 2024-2026 was looked at twice for the encoder. Position sizes use `PORTFOLIO_RISK_SCALE=3`,
  chosen here and not from the paper; it changes return and drawdown together, hardly the Sharpe.
  The universe list was written in 2026, so some forgotten coins are missing. Live order fills were
  not tested against an exchange.

## Reproduce

Run from `backend/` (training needs PyTorch, the price cache needs pyarrow; the bot needs neither):

```
python -m research.data
python -m research.train_encoder --years 2020 2021 2022 2023 2024 2025 2026
python -m research.run_llm
python -m research.evaluate
python -m research.export_site
python -m pytest tests
```

Each January, train the new year's encoder (`--years 2027`). Until then the newest older model is used.
