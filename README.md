# CryptoBot Pro

A self-hosted crypto trading bot with a React dashboard, a backtester and risk controls. It trades daily trends, and starts in **paper mode with virtual money**.

### [Explore the results (interactive)](https://princeadhi123.github.io/Crypto-trading-bot/) · [Open the live dashboard](https://86.50.20.202/)

The dashboard needs a login. Its certificate is self-signed, so your browser will show a warning first.

> **Risk warning:** crypto trading can lose you money. The results below are backtests, not real profits, and past performance does not guarantee future results. This is not investment advice.

## Results

<a href="https://princeadhi123.github.io/Crypto-trading-bot/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/results-dark.svg">
    <img src="docs/results-light.svg" alt="Growth of $10,000 from January 2024 to December 2026, after costs">
  </picture>
</a>

8 January 2024 to 21 December 2026, after a 0.10% fee and 0.05% slippage per trade:

| Strategy | Return | Worst drop | Sharpe | Status |
|---|---|---|---|---|
| **BTC+ETH Trend** | **+79%** | -29% | 0.86 | Default |
| Donchian Ensemble | +51% | -29% | 0.73 | Optional |
| LLM Overseer | +35% | -23% | 0.59 | Experimental |
| Encoder Filter | +17% | -29% | 0.40 | Experimental |
| Hold Bitcoin | -4% | -65% | 0.21 | For comparison |

The start date matters: starting one day earlier gives BTC+ETH Trend +88% instead of +79%, which is what the Backtesting Lab shows.

The three newer strategies come from recent research, including a Transformer and a panel of five LLMs. **None beat the simple trend rule**, and neither AI strategy earned more than the same rules without AI. The gap to Donchian could be luck, because three years is a short test. Method, limits and failed attempts: [research README](backend/research/README.md).

### Over longer periods

Growth up to 22 December 2026. x507 means $10,000 became $5.07 million.

| Strategy | 1 year | 5 years | 10 years | 13 years | Since July 2010 |
|---|---|---|---|---|---|
| BTC+ETH Trend | +13% | +183% | x507 | x855 | x28,000 |
| BTC+ETH Trend Mix (new) | +16% | +185% | x644 | x1,940 | x140,000 |
| Donchian Ensemble | +2% | +68% | x34.1 | x55.5 | x129 |
| LLM Overseer | -6% | +53% | x29 | x44.5 | x103 |
| Encoder Filter | +1% | +44% | x25.9 | x42.2 | x97.8 |
| Hold Bitcoin | -46% | -6% | x53.8 | x70.7 | **x598,000** |

- **BTC+ETH Trend beat Donchian and both AI strategies in every period.**
- **BTC+ETH Trend Mix is new and optional.** It combines two rules, with half of the money each: BTC+ETH Trend, and a faster rule that holds a coin while it is above its 50-day average. The 50-day rule alone earned more over most periods but fell much further: 40% against 30% over five years. Compared with BTC+ETH Trend, the mix earned slightly more so far, but the last five years are a tie, it lost 22% in 2022 against 2%, and it was chosen after seeing these same years.
- **Holding Bitcoin only wins if you started very early.** Counted until today, it is mostly ahead for start dates before August 2012. BTC+ETH Trend is ahead for 164 of 186 start months. Holding also fell by up to 93% on the way, and nobody could really have earned the 2010 result, because the market was tiny. In single good years, such as 2023 and 2024, holding still won.
- **No other single trend rule won in every period.** Fifteen were tested, such as "the price is above its 50-day average", "the price is at a 20-day high" and "move into the 3 strongest coins". Six earned more over 13 years, and all six did worse in the last five.
- **One-minute trading, machine-learning filters and 4-hour trend following** were tried earlier and removed.

Everything that was tried is on the dashboard's **Research Notes** page, on the [results page](https://princeadhi123.github.io/Crypto-trading-bot/) and in the [research README](backend/research/README.md).

## Screenshots

| Dashboard | Backtesting Lab |
|---|---|
| ![Dashboard in paper mode](docs/dashboard.jpg) | ![Comparing strategies in the Backtesting Lab](docs/backtest.jpg) |

## Features

- **Five strategies**, all buy-only and decided on closed daily candles
- **Backtesting Lab** that runs the live strategy code over any period back to Bitcoin's first market price (July 2010), with costs, and ranks it against buying and keeping Bitcoin
- **Research Notes** with every idea that was tried and how it did
- **Risk controls:** drawdown limit, emergency stops, no leverage
- **Live dashboard:** prices, positions, profit and loss, trade history, today's target portfolio
- **Paper mode** on real market prices, with a virtual $10,000
- **Exchanges through CCXT.** Binance is the default and the only one used in testing
- **Security:** login with JWT, optional HTTPS and optional encryption of sensitive database fields

## Quick start

You need Python 3.10 or newer and Node.js 18 or newer.

```bash
git clone https://github.com/Princeadhi123/Crypto-trading-bot.git
cd Crypto-trading-bot
```

### Windows

1. Run `start-backend.bat`. It installs everything and creates `backend/.env`.
2. Set a password (see below), then restart the backend.
3. Run `start-frontend.bat` and open **http://localhost:5173**.

### macOS and Linux

```bash
cd backend
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python main.py
```

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

### Set a password

This step is optional on your own computer and required on a server. Run `python generate-password-hash.py` from the project folder and put the result in `backend/.env`:

```env
ADMIN_USERNAME=admin
ADMIN_PASSWORD_HASH=<hash from the script>
JWT_SECRET=<python -c "import secrets; print(secrets.token_hex(32))">
```

If `ADMIN_PASSWORD_HASH` is empty, the bot answers only requests from the same computer.

The development dashboard connects to `https://localhost:8000`, so run `python generate-certs.py` and set `SSL_CERTFILE=certs/server.crt` and `SSL_KEYFILE=certs/server.key`. To use plain HTTP instead, change the addresses in `frontend/vite.config.js`.

## Strategies

Choose which strategies trade under **Settings → Active Strategies**. The switch on the Strategies page only pauses a selected strategy.

| Strategy | What it does | Coins |
|---|---|---|
| **BTC+ETH Trend** | Holds each coin while its close is above its 50, 100 and 200-day averages, otherwise USDT | BTC and ETH, 47.5% each |
| **BTC+ETH Trend Mix** | Two rules combined, half of the money each: BTC+ETH Trend, and the 50-day rule (hold a coin while it is above its 50-day average) | BTC and ETH, up to 47.5% each |
| **Donchian Ensemble** | Nine breakout rules (5 to 360 days) vote on each coin; calmer coins get larger positions | 20 most traded |
| **LLM Overseer** | The breakout rules, scaled once a week by the average vote of five open-weight LLMs through Snowflake: Kimi K3.1 Pro, GLM-5.3, Gemma 4 31B, Mistral Large 3 and Qwen3-Next 80B | 10 most traded |
| **Encoder Filter** | The breakout rules, each position resized between 0 and 1.5 times by a small Transformer | 20 most traded |

- **Set max drawdown to 50% in Settings.** Most of these strategies have dropped 24 to 42% in past tests, so the default limit of 10% would stop them during a normal dip.
- All but BTC+ETH Trend choose their own coins and ignore the symbol list and the maximum number of positions. They rebalance once a day, after 00:00 UTC.
- If one of them is active with other strategies, their target weights are averaged.
- Stop the bot before switching back to BTC+ETH Trend alone. **Stopping the bot closes its open positions.**
- LLM Overseer needs `SNOWFLAKE_ENV_FILE`. Without it, or with fewer than three answers, the plain breakout rules run. A week costs about 0.04 Snowflake credits.
- Every strategy can be backtested back to 18 July 2010, Bitcoin's first market price. Prices before September 2018 come from
  [Coin Metrics](https://coinmetrics.io/) community data, downloaded once and kept in `backend/data`. Read the early years as
  history: those markets were too small to really trade, so each trade is limited to 10% of the coin's volume that day.
- LLM Overseer's models came out in 2025 and 2026 and may already know the past, so its results may flatter it. "Deploy Winner" cannot pick it
  until it has a year of results from after the newest model's release (23 October 2026).
- To trade Bitcoin alone, set `BTC_TREND_SYMBOLS=BTC/USDT`.

## Settings

The main options in `backend/.env`. All of them are explained in [.env.example](backend/.env.example).

| Setting | Default | Meaning |
|---|---|---|
| `PAPER_TRADING` | `true` | Virtual money only: real trading is locked. `false` unlocks it |
| `PAPER_BALANCE` | `10000.0` | Virtual starting balance |
| `MAX_DRAWDOWN_PERCENT` | `10.0` | Trading stops after a drop this large. Use 50 |
| `BTC_TREND_ALLOCATION` | `0.95` | Share of the account BTC+ETH Trend may invest |
| `PORTFOLIO_RISK_SCALE` | `3.0` | Position size of Donchian Ensemble, LLM Overseer and Encoder Filter |
| `SNOWFLAKE_ENV_FILE` | empty | File holding the Snowflake host and token for LLM Overseer |
| `EXCHANGE_NAME`, `API_KEY`, `API_SECRET` | `binance`, empty | Exchange access for real trading |

### Trading real money

Test in paper mode first. **The three newer strategies have not been tested with real orders.** Then set `PAPER_TRADING=false` and your API keys, restart the backend, and switch to Live mode in Settings. Give the API key trading rights only, never withdrawal rights.

## Risk controls

1. **No leverage:** a purchase never exceeds the free cash.
2. **Drawdown limit:** trading stops if the account falls by the set percentage.
3. **Emergency stop:** each position is sold 25% below its entry price.
4. **Trend exit:** positions are sold when their trend ends.
5. **Split orders:** large orders are split into smaller ones to limit their market impact (TWAP).

## Run it on a server

Run the backend on `127.0.0.1:8000` behind Nginx, using [nginx.conf](nginx.conf) as a template. Build the dashboard with `npm run build` and serve `frontend/dist`. On the server:

- set `HOST=127.0.0.1`, `RELOAD=false`, `ENABLE_DOCS=false`, and leave the `SSL_` settings empty
- create a new `JWT_SECRET` and always set `ADMIN_PASSWORD_HASH`
- use a real certificate if you have a domain (`sudo certbot --nginx -d yourdomain.com`)
- run the backend with [deploy/cryptobot.service](deploy/cryptobot.service), which limits what the bot can touch on the server
- block password guessing with fail2ban, using the two files in [deploy](deploy)
- make the secrets private: `chmod 700 backend && chmod 600 backend/.env backend/certs/server.key`

### Security

- Ten failed logins block an address for 15 minutes in the bot, and for an hour with fail2ban. Sessions last 24 hours.
- Changing `JWT_SECRET` and restarting signs everyone out. Do this if you think a session was stolen.
- Real trading cannot be switched on from the dashboard while `PAPER_TRADING=true`.
- Check the libraries now and then with `npm audit` and `pip-audit -r backend/requirements.txt`.

### Update the server

Pushing to GitHub does not update a running server. On the server, from the project folder:

```bash
git pull
cd backend && venv/bin/pip install -r requirements.txt
cd ../frontend && npm ci && npm run build
```

Then restart the backend service, and copy `frontend/dist` if Nginx serves it from another folder. In paper mode, open positions are kept and the bot carries on by itself if it was running. **With real money, a restart sells the open positions**, and you start the bot again from the dashboard.

If the dashboard shows repeated 401 errors after an update, sign in again.

## Tests and research

```bash
cd backend
pip install pytest
python -m pytest tests

pip install pyarrow            # price cache
python -m research.data        # download price history
python -m research.evaluate    # compare all strategies
python -m research.export_site # refresh the results page in docs/
python -m research.periods     # long tests for the results page and Research Notes
```

The interactive page is served from the `gh-pages` branch. After committing changes in `docs/`, publish them with `git subtree push --prefix docs origin gh-pages`.

Training the Encoder Filter also needs PyTorch. See the [research README](backend/research/README.md).

## Project structure

```
backend/
  main.py                    API and WebSocket server
  api/                       Routes, login, validation
  engine/
    trading_engine.py        Trading loop
    portfolio_execution.py   Daily rebalancing to target weights
    risk_manager.py          Position sizes and limits
    backtester.py            Backtests in the dashboard
    portfolio_backtester.py  Simulator for the portfolio strategies
    strategies/              The five strategies
    model_weights/           Encoder weights and saved LLM decisions
  research/                  Data, training, comparison and results
  tests/
frontend/                    React dashboard
docs/                        Interactive results page
nginx.conf                   Example server setup
CHANGELOG.md                 History of changes
```

<details>
<summary><b>API reference</b></summary>

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/status` | Bot status |
| POST | `/api/bot/start` | Start the bot |
| POST | `/api/bot/stop` | Stop the bot and close its open positions |
| POST | `/api/bot/reset-drawdown` | Resume trading after the drawdown limit was hit |
| GET | `/api/portfolio` | Portfolio stats |
| GET | `/api/positions` | Active positions |
| POST | `/api/positions/close` | Close one position |
| GET | `/api/trades` | Trade history |
| GET | `/api/trades/count` | Number of trades |
| GET | `/api/market/prices` | Live prices |
| GET | `/api/signals/recent` | Recent signals |
| GET | `/api/strategies` | List strategies + enabled state |
| GET | `/api/strategies/plan` | Target weights and the LLM's weekly view |
| PATCH | `/api/strategies/{id}/toggle` | Pause or resume a strategy until the next restart |
| GET/PUT | `/api/settings` | Bot settings |
| GET | `/api/analytics/pnl-chart` | Cumulative P&L chart data |
| GET | `/api/analytics/strategy-performance` | Per-strategy win rate & P&L |
| GET | `/api/analytics/live-performance` | Rolling Sharpe, Kelly, dynamic weights |
| POST | `/api/backtest/run` | Start a backtest (`solo` or `compare`) |
| GET | `/api/backtest/jobs` | List backtest jobs |
| GET | `/api/backtest/jobs/{id}` | Backtest job detail and results |
| POST | `/api/backtest/apply/{id}` | Use a backtest's winning strategy in settings |
| POST | `/api/auth/login` | Sign in, returns a JWT |
| GET | `/api/auth/status` | Whether login is configured |
| WS | `/ws` | Real-time events |

All `/api/*` routes and `/ws` need a login token when `ADMIN_PASSWORD_HASH` is set, except the two `/api/auth` routes. Swagger docs are available at `/docs` when `ENABLE_DOCS=true`.

</details>

Past changes, including removed strategies and why they were removed, are in the [changelog](CHANGELOG.md).
