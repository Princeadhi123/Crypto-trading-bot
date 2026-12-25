# Strategy research, December 2026

[Explore these results interactively](https://princeadhi123.github.io/Crypto-trading-bot/)

Three ideas from recent research were built, tested on data they had not seen, and added to
the bot. **None beat the existing BTC+ETH Trend strategy, which stays the default.** The
Donchian Ensemble is profitable. The two neural ideas did not improve on it, also after both were rebuilt with better models.
A later idea, [half BTC+ETH Trend and half a 50-day rule](#half-and-half), did slightly better and is optional.

## Results after costs (0.10% fee + 0.05% slippage per trade)

Out of sample, 8 January 2024 to 22 December 2026:

| Strategy | Return | Per year | Sharpe | Max drawdown | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|
| BTC+ETH Trend (existing) | +78.6% | 21.7% | 0.86 | -28.9% | +32.5% | +19.6% | +12.6% |
| 1. Donchian Ensemble | +51.0% | 15.0% | 0.74 | -28.8% | +68.2% | -12.0% | +2.0% |
| 2. Encoder Filter | +17.5% | 5.6% | 0.41 | -29.4% | +32.4% | -12.9% | +1.9% |
| 3. LLM Overseer | +35.5% | 10.8% | 0.59 | -22.5% | +47.8% | -2.9% | -5.6% |
| (3 without the LLM) | +37.8% | 11.5% | 0.57 | -26.9% | +54.3% | -5.7% | -5.2% |
| Half existing, half Donchian | +64.9% | 18.4% | 0.85 | -24.6% | +48.8% | +3.0% | +7.6% |
| Hold Bitcoin | +2.1% | 0.7% | 0.25 | -65.0% | +97.4% | -6.3% | -44.8% |
| Hold the top 20 equally | -28.1% | -10.6% | 0.14 | -69.7% | +66.8% | -41.6% | -26.2% |

With doubled costs: existing +69.6%, Donchian +41.5%, LLM +25.9%, Encoder +3.1%.

Three years is a short test. The 90% confidence interval for Donchian minus existing Sharpe is
-0.83 to +0.53, so the gap between those two could be luck.

### Every period of the Backtesting Lab

Up to 22 December 2026: growth and largest drop. Bold means more than BTC+ETH Trend. Tests that start before September 2018 limit
each trade to 10% of the coin's volume that day.

| Strategy | 1 year | 5 years | 10 years | 13 years | Since July 2010 |
|---|---|---|---|---|---|
| BTC+ETH Trend | +13%, -8% | +183%, -29% | x507, -35% | x855, -41% | x28,000, -49% |
| BTC+ETH Trend Mix | **+16%**, -10% | **+185%**, -30% | **x644**, -42% | **x1,940**, -42% | **x140,000**, -43% |
| Donchian Ensemble | +2%, -15% | +68%, -29% | x34.1, -36% | x55.5, -36% | x129, -36% |
| LLM Overseer | -6%, -15% | +53%, -30% | x29, -36% | x44.5, -36% | x103, -36% |
| LLM Overseer without the LLM | -5%, -17% | +60%, -30% | x36.9, -39% | x60.1, -39% | x139, -39% |
| Encoder Filter | +1%, -14% | +44%, -29% | x25.9, -29% | x42.2, -29% | x97.8, -30% |
| All five together (live setup) | +5%, -11% | +98%, -23% | x111, -29% | x206, -29% | x1,870, -35% |
| Hold Bitcoin | -46%, -56% | -6%, -69% | x53.8, -84% | x70.7, -84% | **x598,000**, -93% |
| Hold the top 20 equally | -35%, -49% | -80%, -82% | x42.6, -91% | x49.5, -91% | x300, -91% |

BTC+ETH Trend beat Donchian and both AI strategies in every period. The live setup, all five together, earned less than BTC+ETH Trend
alone every time, with smaller drops over 5 years and longer.

### When does holding Bitcoin win?

Both were started on the first day of every month since July 2010 and kept until 22 December 2026. BTC+ETH Trend is ahead for 164 of
the 186 start months. Holding is ahead for 21 of the first 25, up to July 2012, and by a hair for January 2023.

That depends on where the test stops, and Bitcoin has just fallen by more than half. Over fixed lengths, BTC+ETH Trend was ahead in
89 of 186 tests of 1 year, 94 of 162 of 3 years, 95 of 138 of 5 years and 52 of 78 of 10 years. Holding won 2015, 2016, 2019,
2020, 2023 and 2024; BTC+ETH Trend won 2014, 2017, 2018, 2021, 2022, 2025 and 2026.

### Other trend rules

Fifteen well-known rules with their usual settings, not tuned. Once a day, each decides whether to hold a coin or wait in cash. Unless
a rule says otherwise, it holds BTC and ETH, 47.5% each.

| Rule | Coins | How it works |
|---|---|---|
| Same rule, Bitcoin only | Bitcoin | The BTC+ETH Trend rule with all the money in Bitcoin. |
| Same rule, 10 coins | 10 most traded coins | The BTC+ETH Trend rule on the 10 most traded coins, with a tenth of the money for each. |
| Price above its 50-day average | Bitcoin + Ethereum | Holds a coin while its price is above its average of the last 50 days. Reacts fast, but buys and sells often. |
| Price above its 100-day average | Bitcoin + Ethereum | The same with the last 100 days. |
| Price above its 200-day average | Bitcoin + Ethereum | The same with the last 200 days. Reacts slowly: it buys late and sells late. |
| Golden cross | Bitcoin + Ethereum | Compares two averages instead of today's price. Holds a coin while its 50-day average is above its 200-day average. |
| Averages that favour recent days (EMA) | Bitcoin + Ethereum | Holds a coin while its 20-day average is above its 50-day average and its price is above its 200-day average. Recent days count more in each average. |
| Is the rise speeding up? (MACD) | Bitcoin + Ethereum | Holds a coin while its 12-day average is pulling away upwards from its 26-day average, and sells when the move loses speed. |
| New 20-day high | Bitcoin + Ethereum | Buys when the price is the highest in 20 days. Sells when it is the lowest in 10 days. |
| New 55-day high | Bitcoin + Ethereum | Buys when the price is the highest in 55 days. Sells when it is the lowest in 20 days. |
| Nine new-high rules together | Bitcoin + Ethereum | The Donchian rules, only on Bitcoin and Ethereum. The more of the nine agree, the more it buys. |
| Higher than 90 days ago | Bitcoin + Ethereum | Holds a coin while it costs more than it did 90 days ago. |
| Higher than a year ago | Bitcoin + Ethereum | Holds a coin while it costs more than it did a year ago. |
| Calmer coins get more money | 10 most traded coins | Holds those of the 10 most traded coins that are above their 50-day average. Coins with wild price swings get less money. |
| The 3 strongest coins | 3 of the 20 most traded coins | Every Sunday, moves into the 3 coins that rose the most in the last 90 days, out of the 20 most traded. |

| Strategy | 1 year | 5 years | 10 years | 13 years | Since July 2010 |
|---|---|---|---|---|---|
| BTC+ETH Trend | +13%, -8% | +183%, -29% | x507, -35% | x855, -41% | x28,000, -49% |
| Same rule, Bitcoin only | **+16%**, -7% | **+253%**, -26% | x155, -42% | x278, -42% | **x57,900**, -73% |
| Same rule, 10 coins | +2%, -19% | +6%, -45% | x56.5, -65% | x59.6, -65% | x72.7, -65% |
| Price above its 50-day average | **+19%**, -19% | +177%, -40% | **x744**, -55% | **x3,760**, -55% | **x403,000**, -49% |
| Price above its 100-day average | -4%, -19% | +70%, -40% | x354, -53% | **x1,510**, -53% | **x187,000**, -54% |
| Price above its 200-day average | -2%, -20% | +115%, -28% | x312, -59% | x649, -59% | x27,700, -60% |
| Golden cross | -35%, -41% | -33%, -59% | x108, -69% | x195, -69% | x10,100, -69% |
| Averages that favour recent days (EMA) | +4%, -13% | +149%, -32% | **x559**, -43% | **x1,200**, -43% | **x65,200**, -45% |
| Is the rise speeding up? (MACD) | -17%, -38% | -16%, -51% | x155, -56% | **x1,000**, -56% | **x166,000**, -49% |
| New 20-day high | -3%, -18% | +34%, -39% | **x564**, -39% | **x3,430**, -39% | **x315,000**, -43% |
| New 55-day high | +3%, -15% | +90%, -27% | x328, -43% | **x1,720**, -43% | **x174,000**, -38% |
| Nine new-high rules together | -8%, -11% | +40%, -27% | x155, -35% | x575, -35% | **x40,200**, -35% |
| Higher than 90 days ago | -34%, -35% | +16%, -45% | x237, -60% | x844, -60% | **x111,000**, -57% |
| Higher than a year ago | +6%, -8% | +74%, -35% | x238, -80% | x258, -80% | x2,650, -80% |
| Calmer coins get more money | +6%, -13% | +69%, -27% | x11.8, -30% | x13.4, -30% | x14.9, -30% |
| The 3 strongest coins | -38%, -58% | -92%, -93% | x21.3, -93% | x24.8, -93% | x52.1, -93% |

No rule beat BTC+ETH Trend in every period. Six earned more over 13 years, but all six did worse in the last five, and five of them had
larger drops. Bitcoin alone did better over 1 and 5 years and worse over 10 and 13. Choosing the best of fifteen now would mostly be
choosing the luckiest, so the default stays.

### Half and half

BTC+ETH Trend Mix (`trend_mix_strategy.py`) combines two rules. Each gets half of the money and decides on its own, per coin:

1. **BTC+ETH Trend:** hold a coin only while it is above its 50, 100 and 200-day averages. Careful, but late to come back.
2. **The 50-day rule:** hold a coin while it is above its 50-day average. Early to come back, but fooled more often by short rises.

So a coin above all three averages gets its full share, one above its 50-day average but not all three gets half of it, and one below its 50-day
average is sold.

Why not the 50-day rule alone? It earned more than the mix in four of the five periods, but its largest drop was bigger in all five:

| | 1 year | 5 years | 10 years | 13 years | Since July 2010 | 2022 |
|---|---|---|---|---|---|---|
| BTC+ETH Trend | +13%, -8% | +183%, -29% | x507, -35% | x855, -41% | x28,000, -49% | -2% |
| 50-day rule | +19%, -19% | +177%, -40% | x744, -55% | x3,760, -55% | x403,000, -49% | -40% |
| The mix | +16%, -10% | +185%, -30% | x644, -42% | x1,940, -42% | x140,000, -43% | -22% |

`python -m research.trend_mix` repeats three tests, with pass marks set before the results were seen:

| Test | Pass mark | Result |
|---|---|---|
| Nearby lengths | 40 and 60 days each beat BTC+ETH Trend in 3 of 5 periods | Pass: 40 days in 4, 60 days in 3. 70 days in 2, 80 days in 1 |
| Doubled costs | The 50-day rule still wins 4 of 5 | Pass: 4, also with tripled costs |
| Smaller drops | The mix falls less than the 50-day rule in every period | Pass |

It is not the default. Over five years it is a tie (+185% against +183%), and with doubled costs slightly behind (+157% against +160%). In
2022 it lost 22%, and BTC+ETH Trend 2%. For the Sharpe ratio, the 90% range of the difference includes zero over 5, 10 and 13 years. The rule was also
picked after seeing these years, so only new prices can confirm it.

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

## Tried before and removed

Measured in December 2026, before the strategies above existed. The code is in Git history, commit `20ae613` and earlier.

| Idea | Result |
|---|---|
| One-minute trading: RSI, MACD, Bollinger Bands, EMA scalping, BTC/ETH pairs | 888 paper trades lost $2,803. 51.5% won, but the average win was $5.73 and the average loss $12.58 |
| 600 other stops, targets and time limits for those trades | 97.5% lost money; the rest lost in one half of the sample |
| Several strategies on 15-minute and 1-hour candles, 6 coins | All lost money in 2025-2026 |
| Trend following on 4-hour candles, 6 coins | +34.6% in 2022-2026, against +187% for BTC+ETH Trend. Together they made less than BTC+ETH Trend alone |
| The same with a fixed +75% profit target | +14% instead of +80% |
| Coin rotation into the 2 to 3 strongest coins | +5,000 to +13,000% in 2019-2023, where it was tuned, then -17% to +64% with drops of 50 to 65% |
| Machine-learning filter trained on 519 trades | Would have cut past losses by 76%, but there was no profit to protect. Removed with one-minute trading |
| Fear & Greed index, funding rates | Only served one-minute trading. Removed with it |
| Market regime detection | Never influenced a trade |

## Would trading Bitcoin and Ethereum every hour do better?

No. Eight common kinds of rules were tested on hourly Binance prices (`hourly.py`), in 308 versions: buying only and also selling
short, on BTC+ETH and on ten coins that were large in early 2019. The settings of each kind were chosen on 2019-2022 by Sharpe and
judged on 2023-2026. Every buy or sell costs 0.15%.

Buying only, BTC+ETH, best settings of 2019-2022:

| Rule | 2019-2022 | 2023-2026 | Largest drop, 2023-2026 | Buys per coin |
|---|---|---|---|---|
| BTC+ETH Trend (daily, for comparison) | +719% | +186% | -29% | 28 |
| Hold Bitcoin and Ethereum | +597% | +100% | -68% | 1 |
| Buy at a new high | +402% | +65% | -39% | 71 |
| Two moving averages | +415% | +12% | -58% | 166 |
| Dip in a rising market | +13% | -2% | -14% | 35 |
| Breakout, sold the same day | +226% | -9% | -24% | 332 |
| Buy after a sharp fall | -3% | -22% | -26% | 20 |
| The morning decides the day | +246% | -23% | -45% | 241 |
| Buy what just rose | +155% | -49% | -70% | 592 |
| The same hours every day | -77% | -96% | -97% | 1,453 |

- 91% of the 308 versions lost money in 2023-2026. None beat BTC+ETH Trend, and one beat holding (new high, 5 days: +120%). That one was not the best of 2019-2022, so nobody would have picked it.
- Without costs, 72% would have made money. The gain per trade was too small to pay for them.
- Selling short as well made most of the chosen rules worse.
- Limits: these are common rules, not every idea. BTC+ETH Trend was chosen with some of these years already known. Shorts pay an
  assumed 0.01% every 8 hours. The ten coins were picked in 2026 from those listed in early 2019, which flatters them.

All versions are in `results_hourly.json`.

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
python -m research.periods
python -m research.hourly
python -m pytest tests
```

Each January, train the new year's encoder (`--years 2027`). Until then the newest older model is used.
