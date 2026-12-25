# CryptoBot Pro

A self-hosted crypto trading bot with a React dashboard, a backtester and risk controls. It follows daily price trends with five strategies, two of which use AI, and starts in **paper mode with virtual money**.

### [Explore the results (interactive)](https://princeadhi123.github.io/Crypto-trading-bot/) · [Open the live dashboard](https://86.50.20.202/)

The dashboard needs a login. Its certificate comes from [Let's Encrypt](https://letsencrypt.org/), so browsers open it without a warning.

> **Risk warning:** crypto trading can lose you money. The results below are backtests, not real profits, and past performance does not guarantee future results. This is not investment advice.

**Contents:** [Live setup](#what-the-live-bot-runs) · [Architecture](#architecture) · [Results](#results) · [Screenshots](#screenshots) · [Features](#features) · [Quick start](#quick-start) · [Strategies](#strategies) · [Settings](#settings) · [Risk controls](#risk-controls) · [Server](#run-it-on-a-server) · [Tests and research](#tests-and-research)

## What the live bot runs

- **All five strategies at once**, with a fifth of the money each
- **Virtual money only.** The current paper account started with $10,000 on 23 December 2026
- **One round of trades a day**, shortly after midnight UTC. When few coins are rising, most of the money stays in cash
- **Drawdown limit of 50%**

**When it buys and sells**

| It buys when | It sells when |
|---|---|
| a coin starts rising by the strategies' rules | the coin's rise ends: all of it |
| a coin it holds should get a larger share | a coin has grown larger than planned: only the extra part |
| | a coin falls 25% below its purchase price: all of it, at any time of day |

It always buys first and sells later. It never bets on falling prices, and it is not a day trader: it usually holds a coin for days or weeks.

**What it costs to run**

- **Prices:** free. Binance's price data is public and needs no account or key.
- **AI votes:** about $0.33 a month on Snowflake. Only LLM Overseer needs them.
- **Trading fees:** only simulated with virtual money. With real money, Binance takes about 0.1% of each buy or sell. Paper trades count that fee, and a price 0.05% worse than the one shown, as a real order would get.
- **A server,** if you want the bot to run all the time. It also runs on your own computer.

A new installation runs only BTC+ETH Trend, the default. In backtests, that rule alone earned more than all five together in every period. All five together had smaller drops over 5 years and longer.

## Architecture

<a href="https://princeadhi123.github.io/Crypto-trading-bot/#architecture">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/architecture-dark.svg">
    <img src="docs/architecture-light.svg" alt="How the bot works, from the prices on Binance to the saved trades. The numbers show the nightly round.">
  </picture>
</a>

The picture is [interactive on the results page](https://princeadhi123.github.io/Crypto-trading-bot/#architecture) and on the dashboard's **Architecture** page: select a box to read what it does. The numbers show the nightly round, where all planned trades come from. The same round also runs when the bot starts or the active strategies change. Grey parts work too, but are not part of this round.

1. Shortly after midnight UTC, the bot loads the finished daily prices of 39 coins.
2. Each strategy says how much of each coin it wants. The AI model of Encoder Filter runs every night too. A strategy can also want nothing.
3. Once a week, LLM Overseer also asks its five AI models. On the other nights it uses their last answer.
4. What each strategy wants is added up into one plan. A strategy that does not want a coin adds $0, and its money stays in cash.
5. The bot trades only the difference between the plan and what it holds. Small differences are skipped.
6. Every trade and the new cash amount are saved.

Between those rounds:

- **Every second,** the safety check compares each position with its purchase price, and sells it if it has fallen 25%.
- **The dashboard** is only a window into the bot. Trading goes on when nobody is looking.
- **The Backtesting Lab** runs the same strategy code on old prices, and never touches the account.

| Part | Made with |
|---|---|
| Dashboard | React, Vite, Tailwind CSS, Recharts |
| Server and login | FastAPI, behind Nginx with HTTPS and fail2ban |
| Prices | Binance, through CCXT and a live WebSocket stream; Coin Metrics for old prices |
| Strategies | pandas and NumPy; the encoder is trained in PyTorch |
| AI models | Five open-weight LLMs on Snowflake Cortex |
| Database | SQLite, through SQLAlchemy |

## Results

<a href="https://princeadhi123.github.io/Crypto-trading-bot/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/results-dark.svg">
    <img src="docs/results-light.svg" alt="Growth of $10,000 from January 2024 to December 2026, after costs">
  </picture>
</a>

8 January 2024 to 22 December 2026, after a 0.10% fee and 0.05% slippage per trade:

| Strategy | Return | Worst drop | Sharpe | Status |
|---|---|---|---|---|
| BTC+ETH Trend Mix | +105% | -30% | 0.99 | Optional, newest |
| **BTC+ETH Trend** | **+79%** | -29% | 0.86 | Default |
| All five together | +55% | -22% | 0.80 | Running live |
| Donchian Ensemble | +51% | -29% | 0.74 | Optional |
| LLM Overseer | +36% | -23% | 0.59 | Experimental, uses AI |
| Encoder Filter | +18% | -29% | 0.41 | Experimental, uses AI |
| Hold Bitcoin | +2% | -65% | 0.25 | For comparison |

- **The two simple trend rules did best.** Both AI strategies earned less than the same rules without AI.
- **BTC+ETH Trend Mix was chosen after seeing these years**, so part of its lead can be luck.
- **Three years is a short test.** The gap between BTC+ETH Trend and Donchian could also be luck. The start date matters too: one day earlier gives BTC+ETH Trend +88% instead of +79%.

### Over longer periods

Growth up to 22 December 2026, with the largest drop on the way. x507 means $10,000 became $5.07 million.

| Strategy | 1 year | 5 years | 10 years | 13 years | Since July 2010 |
|---|---|---|---|---|---|
| BTC+ETH Trend | +13%, -8% | +183%, -29% | x507, -35% | x855, -41% | x28,000, -49% |
| BTC+ETH Trend Mix | +16%, -10% | +185%, -30% | x644, -42% | x1,940, -42% | x140,000, -43% |
| Donchian Ensemble | +2%, -15% | +68%, -29% | x34.1, -36% | x55.5, -36% | x129, -36% |
| LLM Overseer | -6%, -15% | +53%, -30% | x29, -36% | x44.5, -36% | x103, -36% |
| Encoder Filter | +1%, -14% | +44%, -29% | x25.9, -29% | x42.2, -29% | x97.8, -30% |
| All five together (live) | +5%, -11% | +98%, -23% | x111, -29% | x206, -29% | x1,870, -35% |
| Hold Bitcoin | -46%, -56% | -6%, -69% | x53.8, -84% | x70.7, -84% | **x598,000**, -93% |

- **BTC+ETH Trend beat Donchian and both AI strategies in every period.**
- **BTC+ETH Trend Mix earned slightly more still, but is not proven.** The last five years are a tie, and in 2022 it lost 22%, against 2% for BTC+ETH Trend. Its faster half, the 50-day rule, earned more alone over most periods, but fell 40% within the last five years.
- **Holding Bitcoin only wins if you started very early.** Counted until today, it is mostly ahead for start dates before August 2012. BTC+ETH Trend is ahead for 164 of 186 start months. Nobody could really have earned the 2010 result, because the market was tiny. In single good years, such as 2023 and 2024, holding still won.
- **No other single trend rule won in every period.** Fifteen were tested. Six earned more over 13 years, and all six did worse in the last five.
- **One-minute trading, machine-learning filters and 4-hour trend following** were tried earlier and removed.

### Would trading Bitcoin and Ethereum every hour do better?

No. Eight common kinds of rules were tested on hourly prices, in 308 versions. Their settings were chosen on 2019-2022 and judged on 2023-2026, years they had not seen, after 0.15% for each buy or sell:

| Bitcoin and Ethereum | 2023-2026 | Worst drop | Buys per coin |
|---|---|---|---|
| **BTC+ETH Trend**, once a day | +186% | -29% | 28 |
| Hold both coins | +100% | -68% | 1 |
| Best hourly rule: buy at a new 7-day high | +65% | -39% | 71 |
| Breakout, sold the same day | -9% | -24% | 332 |
| Follow the morning's direction, sell the same day | -23% | -45% | 241 |
| Buy and sell at the same hours every day | -96% | -97% | 1,453 |

91% of the versions lost money, mostly to fees, and none beat BTC+ETH Trend. Betting on falling prices as well made most of them worse. All eight kinds are in the [research README](backend/research/README.md#would-trading-bitcoin-and-ethereum-every-hour-do-better).

Everything that was tried is on the dashboard's **Research Notes** page, on the [results page](https://princeadhi123.github.io/Crypto-trading-bot/) and in the [research README](backend/research/README.md), with the method and its limits.

## Screenshots

The dashboard as it looked on 24 December 2026, with the live bot's paper account. Select a picture to see it larger.

<table>
  <tr>
    <td width="50%" align="center" valign="top"><b>Dashboard</b><br><br><a href="docs/dashboard.jpg"><img src="docs/dashboard.jpg" width="100%" alt="Dashboard in paper mode, with all five strategies running"></a></td>
    <td width="50%" align="center" valign="top"><b>Strategies</b><br><br><a href="docs/strategies.jpg"><img src="docs/strategies.jpg" width="100%" alt="The five strategies, all active"></a></td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top"><b>Backtesting Lab</b><br><br><a href="docs/backtest.jpg"><img src="docs/backtest.jpg" width="100%" alt="All five strategies compared over five years"></a></td>
    <td width="50%" align="center" valign="top"><b>Research Notes</b><br><br><a href="docs/research.jpg"><img src="docs/research.jpg" width="100%" alt="Research Notes, with everything that was tried"></a></td>
  </tr>
</table>

## Features

- **Five strategies** that only buy, never bet on falling prices, and decide on closed daily candles. Run one, or several with the money split equally
- **Backtesting Lab** that runs the live strategy code over any period back to Bitcoin's first market price (July 2010), with costs, and ranks it against buying and keeping Bitcoin
- **Research Notes** with every idea that was tried and how it did
- **Risk controls:** drawdown limit, emergency stops, no leverage
- **Architecture page** with an interactive picture of how everything works together
- **Live dashboard:** prices, positions, profit and loss, trade history and today's target portfolio, on computers and phones
- **Paper mode** on real market prices, with a virtual $10,000
- **Exchanges through CCXT.** Binance is the default and the only one used in testing
- **Security:** a login, HTTPS, and limits against password guessing. On a server, the bot can write only to its own data folder

## Quick start

You need Python 3.10 or newer and Node.js 20 or newer.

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

### First start

1. Open **Settings** and choose the strategies.
2. Press **Start Bot** on the dashboard. The first purchases follow within about a minute, if any coin is rising.

The dashboard finds the bot by the `PORT` in `backend/.env`. After changing it, restart both.

## Strategies

Choose which strategies trade under **Settings → Active Strategies**. The switch on the Strategies page only pauses a selected strategy.

| Strategy | What it does | Coins |
|---|---|---|
| **BTC+ETH Trend** | Holds each coin while its close is above its 50, 100 and 200-day averages, otherwise USDT | BTC and ETH, 47.5% each |
| **BTC+ETH Trend Mix** | Two rules combined, half of the money each: BTC+ETH Trend, and the 50-day rule (hold a coin while it is above its 50-day average) | BTC and ETH, up to 47.5% each |
| **Donchian Ensemble** | Nine breakout rules (5 to 360 days) vote on each coin; calmer coins get larger positions | 20 most traded |
| **LLM Overseer** | The breakout rules, scaled once a week by the average vote of five open-weight LLMs through Snowflake: Kimi K3.1 Pro, GLM-5.3, Gemma 4 31B, Mistral Large 3 and Qwen3-Next 80B | 10 most traded |
| **Encoder Filter** | The breakout rules, each position resized between 0 and 1.5 times by a small Transformer | 20 most traded |

**Before you start**

- **Leave the drawdown limit at 50%.** These strategies fell 29 to 42% at worst over the last 13 years, so a low limit would stop them during a normal dip.
- **Stopping the bot sells all its coins.** So does pausing every strategy. Restarting the server does not.
- **Changing the active strategies trades at once:** within a minute, the bot sells what the new choice does not want and buys what it does.

**How they trade**

- With several strategies active, the bot averages the share each one wants to give every coin. It adjusts its positions once a day, after 00:00 UTC.
- A coin that you sold by hand, or that the emergency stop sold, is not bought again on the same day (UTC).
- If daily prices are missing, the bot waits for them instead of trading on incomplete data. The dashboard says so.
- To trade Bitcoin alone with BTC+ETH Trend, set `BTC_TREND_SYMBOLS=BTC/USDT`.

**The AI in LLM Overseer**

- It needs `SNOWFLAKE_ENV_FILE`. Without it, or with fewer than three answers, the plain breakout rules run.
- The live bot asks the five models once a week, after Sunday's close. Together with the warehouse time, that costs about $0.33 a month. Backtests use saved answers and cost nothing.
- The models never see coin names, dates or prices. They came out in 2025 and 2026 and may still recognise the past, so the backtest may flatter them. "Deploy Winner" cannot pick this strategy until it has a year of results from after the newest model's release (23 October 2026).

**Old prices**

- Every strategy can be backtested back to 18 July 2010. Prices before September 2018 come from [Coin Metrics](https://coinmetrics.io/) community data, downloaded once and kept in `backend/data`.
- Read the early years as history: those markets were too small to really trade, so each trade is limited to 10% of the coin's volume that day.

## Settings

The strategies, the drawdown limit (50% by default), the virtual cash and the paper or live mode are on the dashboard's **Settings** page. The file `backend/.env` holds the rest. The main options:

| Setting | Default | Meaning |
|---|---|---|
| `PAPER_TRADING` | `true` | Virtual money only: real trading is locked. `false` unlocks it |
| `BTC_TREND_ALLOCATION` | `0.95` | Share of the account BTC+ETH Trend may invest |
| `PORTFOLIO_RISK_SCALE` | `3.0` | Position size of Donchian Ensemble, LLM Overseer and Encoder Filter |
| `SNOWFLAKE_ENV_FILE` | empty | File holding the Snowflake host and token for LLM Overseer |
| `EXCHANGE_NAME`, `API_KEY`, `API_SECRET` | `binance`, empty | Exchange access for real trading |

The login and HTTPS options are explained in [.env.example](backend/.env.example).

### Trading real money

Test in paper mode first. **Only paper trading has been tested with the current strategies.** Then set `PAPER_TRADING=false` and your API keys, restart the backend, and switch to Live mode in Settings. Give the API key trading rights only, never withdrawal rights.

## Risk controls

1. **No leverage:** a purchase never exceeds the free cash.
2. **Drawdown limit:** checked once a day. If the account has fallen by the set percentage from its highest value, the bot stops buying until you reset the limit on the dashboard. A restart does not reset it.
3. **Emergency stop:** checked every second. A position is sold 25% below its average entry price, and not bought back the same day.
4. **Trend exit:** positions are sold when their trend ends.

## Run it on a server

Run the backend on `127.0.0.1:8000` behind Nginx, using [nginx.conf](nginx.conf) as a template. Build the dashboard with `npm run build` and serve `frontend/dist`. On the server:

- set `HOST=127.0.0.1`, `RELOAD=false`, `ENABLE_DOCS=false`, and leave the `SSL_` settings empty
- create a new `JWT_SECRET` and always set `ADMIN_PASSWORD_HASH`
- use a trusted certificate, which is free and works without a domain (see [HTTPS certificate](#https-certificate))
- run the backend with [deploy/cryptobot.service](deploy/cryptobot.service), which limits what the bot can touch on the server. It can write only to `backend/data`, so its database must be there (the default)
- block password guessing with fail2ban, using the two files in [deploy](deploy)
- make the secrets private: `chmod 700 backend && chmod 600 backend/.env backend/certs/server.key`

### HTTPS certificate

The live server uses a free certificate from Let's Encrypt for its IP address, so it needs no domain. To set up the same:

1. Start Nginx with a self-signed certificate first (`python generate-certs.py`), because it does not start without one. Browsers warn about this one.
2. Get the trusted certificate. Use your server's address in place of `203.0.113.10`:

   ```bash
   sudo snap install --classic certbot
   sudo mkdir -p /var/www/letsencrypt
   sudo certbot certonly --webroot -w /var/www/letsencrypt \
     --preferred-profile shortlived --ip-address 203.0.113.10 \
     --deploy-hook "/usr/bin/systemctl reload nginx"
   ```

3. In the Nginx settings, point `ssl_certificate` and `ssl_certificate_key` to `fullchain.pem` and `privkey.pem` in `/etc/letsencrypt/live/203.0.113.10/`. Then run `sudo nginx -t && sudo systemctl reload nginx`.

Good to know:

- **It renews by itself.** A certificate for an IP address lasts only about 6 days. Certbot looks twice a day and renews it about halfway through. Nginx then loads the new one, and the bot keeps running.
- **Keep port 80 open.** Let's Encrypt uses it at every renewal to check that the server owns the address. Everything else on port 80 is sent on to HTTPS.
- **To check it,** `sudo certbot certificates` shows the end date, and `sudo certbot renew --dry-run` tests the renewal.
- **With a domain,** use `-d yourdomain.com` in place of `--preferred-profile shortlived --ip-address 203.0.113.10`. That certificate lasts longer.

### Security

- Ten failed logins block an address for 15 minutes in the bot, and for an hour with fail2ban. Sessions last 24 hours.
- Changing `JWT_SECRET` and restarting signs everyone out. Do this if you think a session was stolen.
- Real trading cannot be switched on from the dashboard while `PAPER_TRADING=true`.
- Check the libraries now and then with `npm audit` and `pip-audit -r backend/requirements.txt`.

### Update the server

Pushing to GitHub does not update a running server. On the server, from the project folder:

```bash
git pull
cd backend && venv/bin/python -m pip install -r requirements.txt
cd ../frontend && npm ci && npm run build
```

Then restart the backend service. If `nginx.conf` or a file in `deploy` has changed, bring over the changes to the copies in `/etc` as well. In paper mode, open positions are kept and the bot carries on by itself if it was running. **With real money, a restart sells the open positions**, and you start the bot again from the dashboard.

If the dashboard shows repeated 401 errors after an update, sign in again.

### Start over with an empty account

1. Press **Stop Bot** on the dashboard, then stop the backend.
2. Delete `trading_bot.db` in `backend/data`, and `trading_bot.db-wal` and `trading_bot.db-shm` if they exist. Copy them first if you want to keep the old trades. If `DATABASE_URL` in `backend/.env` names another place, the files are there.
3. Start the backend again. The account is back at $10,000, the bot is off, and the settings are back to their defaults, so choose your strategies and the drawdown limit again.
4. Press **Start Bot** when you are ready.

## Tests and research

```bash
cd backend
pip install pytest
python -m pytest tests

pip install pyarrow            # price cache
python -m research.data        # download price history
python -m research.evaluate    # compare all strategies since 2022
python -m research.export_site # refresh the results page in docs/
python -m research.periods     # long tests for the results page and Research Notes
python -m research.trend_mix   # the three tests behind BTC+ETH Trend Mix
python -m research.hourly      # would trading every hour do better?
```

The architecture picture is drawn in `frontend/src/architecture.js`. After changing it, run `npm run architecture` in `frontend/` to update this README and the results page.

The interactive page is served from the `gh-pages` branch. After committing changes in `docs/`, publish them with `git subtree push --prefix docs origin gh-pages`.

Training the Encoder Filter also needs PyTorch. See the [research README](backend/research/README.md).

## Project structure

```
backend/
  main.py                    The server: starts everything
  api/                       Routes, login, validation
  engine/
    trading_engine.py        The account, orders and the check every second
    portfolio_execution.py   The daily round
    risk_manager.py          Drawdown limit
    price_feed.py            Live prices
    backtester.py            Backtests in the dashboard
    portfolio_backtester.py  Simulator for the portfolio strategies
    strategies/              The five strategies
    model_weights/           Encoder weights and saved LLM decisions
  research/                  Data, training, comparison and results
  data/                      Database and downloaded prices (not in Git)
  tests/
frontend/                    React dashboard
deploy/                      Service and fail2ban files for a server
docs/                        Interactive results page
nginx.conf                   Example server setup
CHANGELOG.md                 History of changes
```

<details>
<summary><b>API reference</b></summary>

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/overview` | Status, account, open positions and live prices |
| POST | `/api/bot/start` | Start the bot |
| POST | `/api/bot/stop` | Stop the bot and sell all its coins |
| POST | `/api/bot/reset-drawdown` | Buy again after the drawdown limit was reached |
| POST | `/api/positions/close?symbol=` | Sell one coin |
| POST | `/api/positions/close-all` | Sell all coins |
| GET | `/api/trades` | Trade history |
| GET | `/api/trades/count` | Number of trades |
| GET | `/api/strategies` | List strategies + enabled state |
| GET | `/api/strategies/plan` | Target weights and the LLM's weekly view |
| PATCH | `/api/strategies/{id}/toggle` | Pause or resume a strategy (kept after a restart) |
| GET/PUT | `/api/settings` | Bot settings |
| GET | `/api/analytics/summary` | Results of the closed trades |
| GET | `/api/analytics/pnl-chart` | The same results day by day |
| GET | `/api/analytics/strategy-performance` | The same results by strategy |
| POST | `/api/backtest/run` | Start a backtest (`solo` or `compare`) |
| GET | `/api/backtest/jobs` | List backtest jobs |
| GET | `/api/backtest/jobs/{id}` | Backtest job detail and results |
| POST | `/api/backtest/apply/{id}` | Use a backtest's winning strategy in settings |
| POST | `/api/auth/login` | Sign in, returns a JWT |
| GET | `/api/auth/status` | Whether login is configured |
| GET | `/health` | Whether the server runs (no login needed) |

All `/api/*` routes need a login token when `ADMIN_PASSWORD_HASH` is set, except the two `/api/auth` routes. Swagger docs are available at `/docs` when `ENABLE_DOCS=true`.

</details>

Past changes, including removed strategies and why they were removed, are in the [changelog](CHANGELOG.md).
