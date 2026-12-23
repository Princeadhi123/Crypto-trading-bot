# Strategy research, December 2026

[Explore these results interactively](https://princeadhi123.github.io/Crypto-trading-bot/)

Three ideas from recent research were built, tested on data they had not seen, and added to
the bot. **None beat the existing BTC+ETH Trend strategy, which stays the default.** The
Donchian Ensemble is profitable. The two neural ideas did not improve on it, also after both were rebuilt with better models.

## Results after costs (0.10% fee + 0.05% slippage per trade)

Out of sample, 8 January 2024 to 21 December 2026:

| Strategy | Return | Per year | Sharpe | Max drawdown | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|
| BTC+ETH Trend (existing) | +78.6% | 21.7% | 0.86 | -28.9% | +32.5% | +19.6% | +12.6% |
| 1. Donchian Ensemble | +50.5% | 14.9% | 0.73 | -28.8% | +68.2% | -12.0% | +1.7% |
| 2. Encoder Filter | +17.1% | 5.5% | 0.40 | -29.4% | +32.4% | -12.9% | +1.6% |
| 3. LLM Overseer | +35.0% | 10.7% | 0.59 | -22.5% | +47.8% | -2.9% | -6.0% |
| (3 without the LLM) | +37.2% | 11.3% | 0.56 | -26.9% | +54.3% | -5.7% | -5.6% |
| Half existing, half Donchian | +64.7% | 18.4% | 0.85 | -24.6% | +48.8% | +3.0% | +7.4% |
| Hold Bitcoin | -4.1% | -1.4% | 0.21 | -65.0% | +97.4% | -6.3% | -48.2% |
| Hold the top 20 equally | -31.0% | -11.8% | 0.12 | -69.7% | +66.8% | -41.6% | -29.2% |

With doubled costs: existing +69.6%, Donchian +41.0%, LLM +25.4%, Encoder +2.7%.

Three years is a short test. The 90% confidence interval for Donchian minus existing Sharpe is
-0.84 to +0.52, so the gap between those two could be luck.

### Which LLM?

Five newer open-weight models got the same 156 weekly questions as Llama 3.3 70B. The choice was made on the Sharpe ratio of
2024-2025, then checked once on 2026:

| | 2024-2025: return, Sharpe | 2026: return, Sharpe |
|---|---|---|
| **Average of the five (chosen)** | +33.3%, 0.73 | -6.1%, -0.33 |
| Kimi K3.1 Pro | +29.8%, 0.72 | -4.3%, -0.23 |
| Qwen3-Next 80B | +32.6%, 0.71 | -5.2%, -0.25 |
| Gemma 4 31B | +31.3%, 0.69 | -5.8%, -0.30 |
| GLM-5.3 | +29.6%, 0.68 | -4.9%, -0.25 |
| Mistral Large 3 | +32.7%, 0.68 | -8.0%, -0.44 |
| Llama 3.3 70B (replaced) | +23.5%, 0.56 | -7.0%, -0.34 |
| No LLM | +32.4%, 0.66 | -5.8%, -0.24 |

The panel did better than Llama over every longer period, but not better than no LLM:

| LLM Overseer | Panel of five | Llama 3.3 70B | No LLM | Panel minus Llama per year (90% range) |
|---|---|---|---|---|
| 24 Dec 2018 to 2023 | +387% | +324% | +436% | +2.7% (+0.2 to +5.5) |
| 2024 to 22 Dec 2026 | +25% | +15% | +25% | +2.9% (-1.0 to +6.9) |
| All 8 years | +539% | +411% | +617% | +2.8% (+0.5 to +5.1) |

Before 2024 only Gemma, Mistral and Qwen voted: asking Kimi and GLM about those 505 weeks too would have cost about 26 Snowflake credits.
The five models came out between 2025 and October 2026, and most makers do not say where their training data ends, so they may have
recognised these markets. Names, dates and prices are hidden from them.

### Which encoder?

Three new designs were trained year by year and compared on 2020-2023, then the one with the best Sharpe ratio was checked once on 2024-2026:

| | 2020-2023: return, Sharpe, worst drop | 2024-2026: return, Sharpe, worst drop |
|---|---|---|
| **A. New goal, sizes 0 to 1.5 (chosen)** | +238%, 1.45, -26% | +12%, 0.30, -29% |
| B. A plus prices from before Binance | +246%, 1.38, -31% | not looked at |
| C. B, but it can only cut positions | +197%, 1.35, -28% | not looked at |
| First encoder (replaced) | +62%, 1.07, -17% | -2%, -0.04, -17% |
| No encoder (Donchian) | +247%, 1.34, -36% | +38%, 0.60, -29% |

It beat the first encoder in both periods. It beat plain Donchian only on the years used to choose it. The model for 2026 found
nothing that beat the plain rule in its training, so it leaves the positions as they are.

### Since Bitcoin's first market price

18 July 2010 to 22 December 2026, $10,000 at the start, each trade limited to 10% of the coin's volume that day:

| Strategy | Growth | Max drawdown | Coins traded |
|---|---|---|---|
| Hold Bitcoin | x598,000 | -93% | 1 |
| BTC+ETH Trend | x28,000 | -49% | 2 |
| Donchian Ensemble | x129 | -36% | 61 |
| (LLM Overseer without the LLM) | x139 | -39% | |
| LLM Overseer | x103 | -36% | 42 |
| Encoder Filter | x98 | -30% | 61 |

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
   [CryptoGAT](https://arxiv.org/abs/2606.27670), trained the way [DeePM](https://arxiv.org/abs/2601.05975)
   suggests: bad quarters count more, and only half the trading costs do. A first version that set
   positions on its own lost 36.1% in 2024-2026 (`results_round1.json`). The second could only cut
   trend positions, which removed most of the profit. This third one starts as the plain trend rule
   and learns when to deviate.
3. **LLM Overseer** (`llm_strategy.py`), an open-weight decoder model. Built around the finding
   that [LLM agents earn market exposure, not skill](https://arxiv.org/abs/2611.19530), so the
   trend rule trades and five models only scale it weekly, by average vote. Their advice lowers the
   worst drop a little and has not raised returns.

**Also tested, not added:** [Kronos-small](https://github.com/shiyu-coder/Kronos), an open-weight
candlestick decoder. July 2024 to December 2026: -29.3%. Its 1,280 forecasts had no relation to what
happened next (rank correlation -0.002). This fits a study of
[seven frozen forecasting models](https://arxiv.org/abs/2612.03609) that all lost money on hourly Bitcoin.

## How the test avoids fooling itself

- **No look-ahead.** Weights for a day use candles up to that day and earn from the next one.
  A test hides the future and checks that past weights do not change.
- **Unseen data only for the encoder.** Each year's encoder saw only earlier years.
- **Not guaranteed for the LLMs.** They are newer than nearly all of the test, so coin names, dates and prices are hidden from them.
  The Backtesting Lab will not pick LLM Overseer as the winner before it has a year of results after 23 October 2026.
- **Dead coins included.** LUNA, FTT and other failures are in the universe, picked monthly by volume.
- **Limits.** BTC+ETH Trend was picked after comparing several rules on this same history,
  so its own result may be flattering. 2024-2026 was looked at three times for the encoder, once per version, and 2020-2023 was used to choose the current one. Position sizes use `PORTFOLIO_RISK_SCALE=3`,
  chosen here and not from the paper; it changes return and drawdown together, hardly the Sharpe.
  The universe list was written in 2026, so some forgotten coins are missing. Live order fills were
  not tested against an exchange.

## Reproduce

Run from `backend/` (training needs PyTorch, the price cache needs pyarrow; the bot needs neither):

```
python -m research.data
python -m research.train_encoder --years 2020 2021 2022 2023 2024 2025 2026 --processes 5
python -m research.run_llm --start 2024-01-01
python -m research.run_llm --models gemma-4-31b mistral-large3 qwen3-next-80b-a3b
python -m research.evaluate
python -m research.export_site
python -m pytest tests
```

Each January, train the new year's encoder (`--years 2027`). Until then the newest older model is used.
