# Changelog

Newest first. Older entries describe strategies and features that have since been removed.

## Dec 30, 2026 — Login with a password only

- The login page no longer asks for a username. `ADMIN_USERNAME` in `backend/.env` is no longer used and can be deleted. The limits against
  password guessing are unchanged.
- `export_trades.py` no longer has the `--user` option.

## Dec 25, 2026 — Clearer architecture picture

- It now says that all strategies decide every night, including the AI model of Encoder Filter. Only the AI vote of LLM Overseer is weekly.
- The picture and its texts now say that a strategy can also choose cash, and that the parts of all strategies are added together. The bot itself is unchanged.

## Dec 24, 2026 — Paper trades as strict as backtests

- Paper trades now get a price 0.05% worse than the one shown, as real market orders often do. Backtests already did this. Before, paper
  trades got the exact price and paid only the 0.10% fee. Trades made earlier are unchanged.

## Dec 24, 2026 — Hourly trading tested

- Eight common kinds of hourly rules were tested in 308 versions, after costs. In 2023–2026, 91% lost money and none beat BTC+ETH Trend, so
  none was added. The results are on the Research Notes page, the results page and in the research README.
- New script: `python -m research.hourly`. The bot itself is unchanged.

## Dec 24, 2026 — Full audit (version 2.1)

The whole bot was reviewed: trading, strategies, backtests, login, server setup and dashboard. The strategies' rules and published
results are unchanged.

**Trading**

- Trades, cash, the drawdown limit and whether the bot is running are saved together, so a crash cannot leave one without the other. If the
  database cannot be written, the bot keeps the trades, tries again and makes no new ones until they are saved.
- A coin that you sell by hand, or that the emergency stop sells, is not bought again on the same day (UTC).
  Before, a restart or a change of settings could buy it right back.
- The drawdown limit remembers the account's highest value. Before, every restart started it afresh. New accounts start with a limit of 50%
  instead of 10%.
- If daily prices are missing, the bot waits for them. Before, it could trade on an incomplete list of coins. The dashboard shows the reason.
- Pausing every strategy sells all coins within a minute, because no rule would watch them any more.
- With real money, an order whose answer got lost is looked up and never sent twice. Real trading remains untested.

**Dashboard**

- It asks the bot for news every second and says clearly when it gets no answer. Before, old numbers could stay on the screen without a sign.
- It also asks before it stops the bot or changes strategies while the bot runs, and says what will happen. Failed actions are shown.
- New: recent trades, why each coin was sold, where the money is, and "Sell all" in one step.
- Amounts have two decimals, small prices show enough digits, and grey text is easier to read. The profit chart starts at zero.
- An expired session leads to the login page with an explanation.

**Setup and server**

- `npm run dev` works right after the installation. Before, it looked for the bot at an address that a new installation does not use.
- The database is now in `backend/data`. An existing `DATABASE_URL` in `backend/.env` stays in use.
- With the new `deploy/cryptobot.service`, the bot can write only to `backend/data`, and a backtest that needs too much memory no longer ends the bot.
- With the new `nginx.conf`, the dashboard loads in a third of the size, and browsers never show an old version after an update.
- fail2ban counts wrong passwords also when the address of the request is written in an unusual way.

**Removed, because nothing used them:** the WebSocket `/ws`, split orders (TWAP), the encryption option, the symbol list and the maximum
number of positions, and the routes `/api/status`, `/api/portfolio`, `/api/positions` (list), `/api/market/prices`, `/api/signals/recent`
and `/api/analytics/live-performance`. `/api/overview` and `/api/analytics/summary` replace them.

## Dec 24, 2026 — Trusted HTTPS certificate

- The live dashboard has a certificate from Let's Encrypt for its IP address. Browsers no longer show a warning, and the address is the same.
- It lasts about 6 days and renews by itself. Port 80 must stay open for that.
- `nginx.conf` answers the ownership check of Let's Encrypt, and the README explains how to set up the certificate, with or without a domain.

## Dec 23, 2026 — Architecture page

- The dashboard has a new Architecture page: an interactive picture of how prices become trades. It shows the nightly round, the check
  every second, what happens when you open the dashboard, and backtests. Select a box to read what it does.
- The results page shows the same picture, and the README a fixed version of it. All three are drawn from `frontend/src/architecture.js`.

## Dec 23, 2026 — README and results page rewritten

- Both now describe the live setup: all five strategies together, which was measured for the first time. Over 5 years it made +98% with a
  largest drop of 23%, against +183% and 29% for BTC+ETH Trend alone. The old figure was for four strategies.
- The interactive chart shows BTC+ETH Trend Mix and all five together. The comparison since 2024 now runs to 22 December 2026.
- The README has new screenshots, steps for the first start and for starting over with an empty account, and the right Node.js version (20).
- Correction: the starting balance and the drawdown limit are set on the Settings page. The `.env` file has no effect on them.

## Dec 23, 2026 — No more "database is locked"

- The dashboard can read the database while the bot saves trades. Before, page requests failed when a save took longer than 5 seconds.
- Two saves at the same moment now wait up to 30 seconds for each other instead of 5, so a trade record is not lost.
- The database now has two helper files next to it, `trading_bot.db-wal` and `trading_bot.db-shm`. Stop the bot before copying the file by hand.

## Dec 23, 2026 — What BTC+ETH Trend Mix combines

- The dashboard, the results page and the READMEs now name its two rules, what it holds in each case, and why it was chosen over the
  50-day rule alone: that one earned more over most periods, but its largest drop was bigger in every period.

## Dec 23, 2026 — New optional strategy: BTC+ETH Trend Mix

- Half of the money follows BTC+ETH Trend, half holds each coin while it is above its 50-day average. It is off until you select it in
  Settings, and it can be tested in the Backtesting Lab.
- It earned slightly more than BTC+ETH Trend in every period so far, with larger drops over 1, 10 and 13 years. The last five years are a tie.
- Research Notes and the results page show how it was tested and why it is not the default. `python -m research.trend_mix` repeats the tests.
- Backtest results show the names of the strategies, such as "BTC+ETH Trend" instead of "Btc_trend".

## Dec 23, 2026 — Trend rules explained

- Research Notes and the results page explain in one sentence how every strategy and trend rule works, under its name.
- Names such as "Golden cross" and "MACD crossover" are explained or replaced by plain ones.
- A label next to each name shows which coins it trades.

## Dec 23, 2026 — Research Notes

- New page with everything that was tried and how it did: the four strategies over 1, 5, 10 and 13 years and since Bitcoin began,
  15 other trend rules, the AI ideas and the strategies that were removed. The README and the public results page show the same.
- Holding Bitcoin beats BTC+ETH Trend only for start dates before about August 2012, counted until today. In single years it won 6 of the last 13.
- Six of the 15 other trend rules earned more over 13 years, but none did in every period, so BTC+ETH Trend stays the default.
- The numbers come from `python -m research.periods`.
- Correction: the entry of 17 December gives +44% for BTC+ETH Trend in 2021. New tests give about +100%.

## Dec 23, 2026 — Clearer strategy and coin choice in the Backtesting Lab

- Each strategy now shows the coins it trades. The BTC and ETH choice is inside BTC+ETH Trend, the only strategy that uses it.
- Previous Runs say what was tested, such as "All 4 strategies compared", instead of "Compare" or "Solo".
- An X removes a run from that list, in the browser you use.

## Dec 23, 2026 — Years instead of days in the list of backtests

- Previous Runs and the tested period say "13 years" or "Since Bitcoin began", like the buttons. Before, they said 4746d or 6002d.

## Dec 23, 2026 — Opening an earlier backtest while one is running

- Clicking a previous run during a new test showed its results for a moment and then they vanished. Now they stay open, and a
  button shows the new results when that test is finished.
- A running test is picked up again when you leave the Backtesting Lab and come back.
- A failed test now says why it failed.

## Dec 23, 2026 — Who decides what on the Strategies page

- The target portfolio now says that trend rules pick the coins, which LLMs voted on the sizes and which one wrote the comment.
- The bars are explained: they show how much of the money goes into each coin, not profit.
- The Encoder Filter card says which encoder it uses: a small AI model trained for this project.

## Dec 23, 2026 — The dashboard fits on phones

- On phones the menu is behind a button at the top left. Before, it took more than half of the screen and cut off the amounts.
- Every page fits the width of a phone. Trades and strategy metrics are shown as blocks instead of wide tables.
- Backtesting Lab on phones: the leaderboard shows the return and the largest drop. Tap a row for the rest.
- The colours of the BUY, SELL, open and closed labels were missing on every screen and are back.

## Dec 23, 2026 — Buy and hold in the leaderboard

- Backtesting Lab: buying Bitcoin on the first day and keeping it is now a row in the leaderboard and can win the trophy.
  "Deploy" always uses the best strategy, because the bot has no buy-and-hold mode. Tests of a single strategy show the leaderboard too.
- New test periods: 10 and 13 years instead of 8.
- A strategy without AI is now compared over the whole test. Before, only the years the encoder could not know counted for everyone.
- Returns above 10,000% are shown as a multiple in every row, not only in some.

## Dec 23, 2026 — Two small fixes

- Two backtests at the same time no longer fail after someone has logged in to the server. To get this, copy
  `deploy/cryptobot.service` to the server again (the commands are at the top of the file).
- LLM Overseer: the running bot now lists the coins in the same order as the backtests did, so it asks exactly the same question.

## Dec 23, 2026 — Better LLMs and a better encoder

- LLM Overseer: a panel of five open-weight models replaces Llama 3.3 70B. Kimi K3.1 Pro, GLM-5.3, Gemma 4 31B, Mistral Large 3
  and Qwen3-Next 80B each vote and the average counts. 8 years: +544% instead of +416%.
- Encoder Filter: new training goal, more features, and it can now also enlarge positions. 8 years: +393% instead of +136%, with a
  larger worst drop (-29% instead of -17%).
- Neither beats the same rules without AI yet (+618% and +546%).
- "Deploy Winner" only picks a strategy with an AI model if at least a year of the test is new to that model.

## Dec 23, 2026 — Backtest dates

- BTC+ETH Trend tested alone now covers all the days you ask for. Its 200-day average used up the first 200 of them.
- The Backtesting Lab shows the dates it really tested.
- LLM Overseer and Encoder Filter can be tested over any period instead of from January 2024 and
  2022. That took 279 more weekly LLM decisions and encoders for 2020 and 2021. "Deploy Winner" ignores the years a
  model may already know.
- "Since Bitcoin began": every strategy can be tested back to 18 July 2010, Bitcoin's first market price, with a
  hold-Bitcoin comparison. Prices before September 2018 come from Coin Metrics, and 227 more LLM decisions were added.
- The page lists the coins each strategy can trade and shows the profit per coin. A run that hits the max drawdown
  limit now says when it stopped buying.

## Dec 22, 2026 — Security audit

Security
- Login: 10 failed attempts block an address for 15 minutes, and wrong names and wrong passwords take equally long.
- Without a password, the API answers only requests from the same computer. It used to be open to everyone.
- The live connection no longer puts the login token in the URL, where server logs recorded it.
- Real trading is locked while `PAPER_TRADING=true`; the setting was documented but not enforced.
- Limits on request size (also without a Content-Length), backtest input and the number of running backtests.
- All libraries updated to versions without known vulnerabilities. `python-jose` is replaced by `PyJWT`, unused ones are gone.
- New `deploy/` folder (restricted systemd service, fail2ban) and a stricter `nginx.conf`.
- `export_trades.py` checks the server's certificate before sending your password.

Fixes
- Restarting the backend keeps paper positions and resumes the bot. It used to sell everything and stay stopped.
- Pressing Start twice quickly could start two trading loops.
- Saving any setting could overwrite the cash balance with an older one.
- Real orders: a sell can no longer be sent twice, unfilled orders do not count as filled, rounding leftovers do not block a sale.
- Paused strategies stay paused after a restart. "Trades today" starts at zero each day.
- A restart after a backtest no longer hangs for 90 seconds. The profit factor shows "—" instead of 9999 before any loss.
- Settings shows why saving failed, and no longer offers coins that were refused. Expired sessions return to the login page.

## Dec 22, 2026 — Correct buy prices

- Portfolio strategies fetch the live price of every coin right before trading. Before this, coins bought just
  after pressing Start could be recorded at the previous day's close. Without live prices, the bot waits.
- Dashboard: combined strategies are labelled as such, and the fixed "100%" and 10x take-profit placeholders are gone.

## Dec 22, 2026 — Live prices

- Prices come from Binance's live stream, about one update per second, instead of a request every 4 seconds.
  If the stream fails, the requests take over until it is back (`backend/engine/price_feed.py`).
- The dashboard shows BTC, ETH, BNB, SOL, XRP and DOGE first again. MATIC, which Binance no longer trades,
  is replaced by POL.

## Dec 22, 2026 — Three research strategies and a results page

- New strategies: Donchian Ensemble, LLM Overseer (Llama 3.3 70B) and Encoder Filter (Transformer).
  None beat BTC+ETH Trend, which stays the default. Results and method: [backend/research/README.md](backend/research/README.md).
- Portfolio trading: these strategies set target weights for up to 20 coins and rebalance once a day.
- Backtesting Lab can compare all four strategies one by one.
- Strategies page shows the target portfolio, and marks a strategy active only if it is selected in Settings.
- Interactive results page in `docs/`, and the first automated tests in `backend/tests/`.

## Dec 17, 2026 — Unused features removed

Removed features that never influenced a trade:
- Market regime detection (`regime_detector.py`): computed but unused, and the "Live Market
  Regimes" panel was never filled. Also removed from backtest reports.
- VaR / CVaR / Sharpe / Sortino reporting (`var_calculator.py`) and the Analytics page: display
  only, and it showed placeholder numbers until 5 trades had closed. Backtest reports still
  include Sharpe, Sortino and max drawdown, calculated by the backtester itself.

## Dec 17, 2026 — Trend Following (4h) removed

The 4h Trend Following strategy was removed (`trend_strategy.py`, its risk-sizing flag and
its UI). It was profitable on 2022–2026 (+34.6%, max DD -9.1%) but far behind BTC+ETH Trend
(+187%), most of its profit came from 2024 and two coins (SOL, XRP), and running both
together cut the 5-year result from about +192% to about +115% because they share cash.
Backtests now run on daily candles only, on BTC and ETH. It can be restored from git
history (commit `5018ea0` or earlier).

## Dec 17, 2026 — BTC+ETH 50/50

`btc_trend` now trades Bitcoin and Ethereum, 47.5% of the portfolio each (same 50/100/200-day
rule per coin), and is shown as "BTC+ETH Trend". The correlation guard no longer blocks the
second coin, and an entry larger than the free cash is reduced to fit (engine and backtester).
`BTC_TREND_SYMBOLS=BTC/USDT`, or removing ETH/USDT from the symbol list, switches back to
Bitcoin alone at 95%. App backtester, daily candles:

| Period | BTC+ETH 50/50 | BTC alone |
|---|---|---|
| 2019–2026 | +2,215%, max DD -35.8%, 105 trades | +2,138%, -41.8%, 49 trades |
| 2022–2026 | +186.8%, -28.9%, 57 trades | +252.8%, -25.9%, 27 trades |
| 2024–2026 | +85.3%, -28.9%, 37 trades | +81.0%, -25.9%, 22 trades |

By year (50/50): 2019 +64%, 2020 +161%, 2021 +44%, 2022 -2%, 2023 +52%, 2024 +38%,
2025 +20%, 2026 +13%. Since 2022 it made less than BTC alone (ETH was weaker), but it has
fewer flat years.

## Dec 17, 2026 — Cleanup: only the validated strategies remain

Removed everything that lost money in testing, so the app only runs what was validated:
- Strategies: RSI Mean Reversion, MACD Momentum, Bollinger Bands, EMA Scalping, Statistical Arbitrage
- HFT / 1m mode, the signal ensemble, the Fear & Greed sentiment filter, the funding-rate signal
- The ML filter and its training pipeline (`backend/ml/`), plus scikit-learn and joblib from `requirements.txt`
- Matching API endpoints (`/analytics/sentiment`, `/analytics/funding-rates`, `/analytics/ml-training-data`, `/ml/status`, `/ml/retrain`) and UI sections

The backtester now has two modes, `solo` (selected strategies together, as the live engine runs
them) and `compare` (each strategy alone plus combined). Old strategy ids in saved settings are
ignored. The `hft_mode` database column stays so existing databases still load. Backtest results
are unchanged: BTC Trend 2022–2026 +252.8%, Trend Following (4h, risk 1%) +34.6%.
The previous code is in commit `20ae613` if anything needs to be restored.

## Dec 17, 2026 — Strategy Search: BTC Trend (new default)

Compared documented strategies portfolio-wide on 12 major coins (daily candles 2019–2026,
long-only, no leverage, 0.15% cost per unit of turnover). Tuned on 2019–23, checked on
2024–26. The literature finds time-series momentum (trend) well supported and
cross-sectional coin rotation weak, and the test agreed:
- **Coin rotation** (hold the top 2–3 coins by momentum): +5,000–13,000% in 2019–23, then
  -17% to +64% with 50–65% drawdowns on 2024–26. It fell apart on unseen data.
- **Trend with volatility targeting** (each coin above its 50-day SMA, sized to 40% target
  volatility): about -28% max drawdown in both periods, but modest returns.
- **Bitcoin trend filter:** the most consistent result, positive across all SMA lengths and both periods.

**New: `BtcTrendStrategy`** (`engine/strategies/btc_trend_strategy.py`), now the default.
It holds BTC (95% of the portfolio, `BTC_TREND_ALLOCATION`) only while the daily close is
above its 50, 100 and 200-day SMAs, and holds USDT otherwise. 25% emergency stop (never hit
2019–2026). App backtester results, BTC/USDT daily:

| Period | Return | Max DD | Trades | Profit factor | BTC buy-and-hold |
|---|---|---|---|---|---|
| 2019–2026 | +2,138% | -41.8% | 49 | 3.42 | +1,091%, -77% DD |
| 2022–2026 | +252.8% | -25.9% | 27 | 3.82 | -5%, -67% DD |
| 2024–2026 (unseen) | +81.0% | -25.9% | 22 | 2.64 | +4%, -65% DD |

By year: 2019 +67%, 2020 +155%, 2021 +28%, 2022 0%, 2023 +87%, 2024 +56%, 2025 -1%, 2026 +16%.
Much of the long-run figure comes from the 2019–21 bull market. Expect flat years, and a
win rate around 30%: many small losses, a few large trend gains.

**Recommended settings:** strategy `btc_trend` only, BTC/USDT in the symbol
list, **max drawdown 50%**. The strategy's own historical drawdown reaches about 42%, so a
lower circuit breaker would halt it mid-trend. The allocation sizing ignores the
per-trade risk setting. Running it together with `trend` means both compete for the same cash.

## Dec 16, 2026 — Profitability Overhaul (Trend Following on 4h)

**Diagnosis of 888 closed paper trades** (all 1m HFT mode, Mar–Apr and Nov–Dec 2026):
-$2,803 total, and every strategy, symbol and regime lost money. 51.5% win rate, but
average win +$5.73 vs average loss -$12.58.
- HFT stops were 0.5–0.6% wide, so the 0.2% round-trip fee was a third of every stop.
- The HFT trailing stop (arm at +0.5%, trail 0.3%) locked in ≈ +0.2% gross, i.e. ≈ 0%
  after fees. 400 "wins" averaged +$3.33 while 406 stop-outs averaged -$13.32.
- Replaying the same 888 entries on real 1m Binance candles reproduced the live result
  (-0.182% vs -0.187% per trade). 97.5% of 600 alternative SL/TP/trailing/time-exit
  configurations still lost money. The few positive ones were negative in the first half
  of the sample and positive in the second, so the entries have no edge that survives fees.

**Timeframe study** (6 coins, long-only, fees 0.1%/side + 5 bps slippage):
every tested strategy lost money out-of-sample (2025–26) on 15m and 1h. EMA-trend
following on 4h was the only family positive both in-sample (2022–24) and out-of-sample.

**New: `TrendFollowingStrategy`** (`engine/strategies/trend_strategy.py`), now the default:
- Entry: EMA20 crosses above EMA50 while close > EMA200, on **closed** 4h candles (no repainting)
- Exit: 4×ATR chandelier trail (highest close since entry, ATR recomputed every candle) or EMA20 < EMA50
- No fixed take-profit. Capping at +75% cut the result from +80% to +14%, because a few
  +100–350% trends carry the strategy.
- Runs outside the ensemble, bypasses the sentiment/funding/ML gates (they were tuned on
  1m/5m trades), and uses its own 4h feed (1000 candles) regardless of HFT mode.
- Risk sizing for trend trades skips the extra volatility scaling (it double-counted the
  stop distance) and the correlation guard (trend following holds coins that trend together).
- Backtester parity: the backtester runs the identical entry/trail/exit logic and supports
  `4h` with up to 1825 days of history.

**Backtest (app's own Backtester and RiskManager, 6 coins, Jan 2022 – Dec 2026)**

| Settings | Return | Max DD | Profit factor | Sharpe |
|---|---|---|---|---|
| Risk 1%, max drawdown 20% (**recommended**) | +34.6% | -9.1% | 1.54 | 0.72 |
| Risk 2%, max drawdown 20% | +25.4% | -14.4% | 1.31 | 0.47 |
| Risk 1%, max drawdown 10% | +16.7% | -8.0% | 1.36 | 0.50 |

Per year at the recommended settings: 2022 -6.1%, 2023 +2.8%, 2024 +28.7%, 2025 +1.5%,
2026 +5.9%. For comparison, buy-and-hold of the same coins returned -40% over the period.
The edge is real but concentrated: on 4h, SOL and XRP produced most of the profit while ETH
and DOGE lost. Expect long flat or losing stretches between big trends.

**Settings for this strategy:** Standard mode (HFT off), strategy `trend` only, all 6 coins,
max risk per trade 1%, max drawdown 20%. Superseded as the default by BTC Trend (see above).

## Jul 2, 2026 — ML Adaptive Filter + Profitability Fixes

**Data analysis of 519 closed trades revealed the core problem:** 41% win rate with
average losses 4x larger than average wins (avg stop-loss -$13.74 vs avg take-profit +$3.44).

**New: ML Adaptive Signal Filter (Phase 3 delivered)**
- `backend/ml/trainer.py` — gradient-boosting win-probability model, walk-forward validated (no lookahead), threshold selected by maximizing out-of-fold PnL
- `backend/engine/ml_filter.py` — scores every candidate entry in the trading loop; blocks entries below the learned win-probability threshold; scales confidence by model conviction
- **Adaptive loop**: every 25 closed trades the model retrains in the background on all accumulated data and hot-reloads
- `backend/ml/backtest_generator.py` — generates additional labeled training data for free by replaying strategies over real Binance history: `python -m ml.backtest_generator --days 30`
- New endpoints: `GET /api/ml/status`, `POST /api/ml/retrain`
- Initial model results: walk-forward AUC 0.61; filtering at the learned threshold would have cut historical losses by 76%

**Profitability & Correctness Fixes**
1. **Fee-aware minimum R:R gate** in RiskManager (`RISK_MIN_NET_RR`, default 1.2) — rejects entries whose reward after 0.2% round-trip fees doesn't beat risk
2. **Paper mode now trades on REAL Binance candles** via a public keyless data client — previously signals were computed on simulated random walks
3. **Binance rate-limit ban risk fixed** — price polling 1s → 3s with CCXT rate limiter enabled
4. **Price desync fixed** — `_fetch_current_price` prefers live market prices over cached/simulated OHLCV closes
5. **ML dataset hygiene** — `/api/analytics/ml-training-data` no longer mixes paper and live trades

## Feb 24, 2026

**Critical Production Bugs Fixed:**

1. **DB Commit Crash After Live Order Orphans Trade**
   - Fixed: ActivePosition now tracked in memory before DB commit
   - Impact: Prevents orphaned live trades if database write fails

2. **Pairs Naked Exposure Pre-validation**
   - Fixed: Pre-validates sizing for both legs before executing any API calls
   - Impact: Prevents naked hedge exposure if primary leg fails minimum notional

3. **Partial TWAP Fill Skips DB Update**
   - Fixed: Persists partial fill reduced quantity to DB before returning
   - Impact: Prevents PnL desync and position amnesia on restart

4. **Trailing Stop Lost on Restart**
   - Fixed: Batches trailing stop loss updates to DB after exit condition checks
   - Impact: Preserves trailing stops across bot restarts

5. **Total Realized PnL Wiped on Restart**
   - Fixed: Aggregates today's closed PnL from DB on startup
   - Impact: Dashboard realized PnL persists across sessions

6. **Price Jump on Bot Start (Simulated OHLCV Overwriting Live Prices)**
   - Fixed: Don't overwrite `market_prices` with simulated OHLCV close in paper mode
   - Impact: Paper trading now tracks real market prices from background refresh loop

7. **Stop-Loss Death Spiral (Paper Entry Price Mismatch)**
   - Fixed: Snap paper entry price to live market price before sizing
   - Impact: Prevents immediate stop-loss hits due to simulated vs live price discrepancy

8. **DataFrame Ambiguity Crash After Hot-Reload**
   - Fixed: Replace DataFrame `or` operator with explicit `is not None` checks
   - Impact: Prevents "truth value of DataFrame is ambiguous" crash in pairs trading

9. **Pairs Pre-validation Abort Log Spam**
   - Fixed: Downgraded log level from INFO to DEBUG
   - Impact: Reduces noise when portfolio is in drawdown and risk manager blocks trades

**All fixes committed and tested in production.**
