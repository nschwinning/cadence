# Cadence

Cadence is an AI paper-trading application. It combines a Quantara-style asset
universe (managed asset list with metadata), an AI asset recommender, and an AI
portfolio manager that runs paper trades through **Alpaca** with a **daily
rebalance**.

## What it does

- **Asset universes** — managed lists of stocks and crypto with metadata, market
  data, and SEC EDGAR fundamentals; an AI recommender proposes additions.
  See *Universes and watchlist* below.
- **AI paper-trading sessions** — build a portfolio and the AI runs it as paper
  trades on Alpaca with a daily rebalance (plus a weekend crypto-only rebalance).
  A build creates an empty shell; the opening allocation runs as the session's
  first rebalance, so every rebalance enhancement applies to it too.
- **Rules-based portfolios** (off by default) — paper portfolios that fixed technical rules manage
  instead of an AI, with or without indicators, rebalanced daily, weekly or monthly. See
  *Rules-based portfolios* below.
- **Per-session configuration** — AI model (from a fixed catalog, for comparing
  models), technical indicators, company fundamentals, the price-ML signal, news
  sentiment, stop-loss, risk guardrails, and learning feedback are frozen at build
  time; benchmark and asset scope can be changed on a running session. Capital can be increased
  mid-session, with returns computed time-weighted so contributions don't distort
  performance.
- **Analytics** — value snapshots, time-weighted return, Sharpe, per-session and
  multi-session comparison charts, benchmark overlays, sector-performance
  breakdowns, per-portfolio AI (LLM) cost, and daily P&L reports via Pushover.
  Each AI run is recorded for per-run performance attribution.
- **Backtests** (QA only, off by default) — run bot presets over past prices on 5-minute,
  hourly and daily bars and compare them with buy-and-hold, or test the portfolio rules.
  See *Backtests* below.

## Tech stack

- **Backend**: FastAPI, Pydantic v2, SQLAlchemy 2.0 (typed ORM), Alembic
  migrations, PostgreSQL, `uv`-managed Python 3.12. AI via the `openai-agents`
  SDK, optionally routed through a **LiteLLM** model-gateway proxy whose
  spend logs back the per-portfolio AI cost view; market/broker access via Alpaca.
- **Frontend**: React 19 + TypeScript, Vite, TanStack Query, React Router,
  Tailwind CSS, Vitest + React Testing Library.
- **Infra**: Docker Compose (Postgres, backend, frontend, a cron sidecar for
  the daily rebalance trigger plus a weekend crypto-only rebalance, and a
  sentiment-scoring sidecar that serves FinBERT news-tone inference via ONNX
  Runtime, out-of-process so the backend stays lean).

## Ports

| Service   | Host port | Container port |
| --------- | --------- | -------------- |
| Postgres  | 5435      | 5432           |
| Backend   | 8002      | 8000           |
| Frontend  | 5174      | 5173           |

## Running

### Docker Compose (everything in containers)

```sh
cp .env.example .env   # adjust secrets as needed
docker compose up --build
```

- Backend: http://localhost:8002 (health at http://localhost:8002/health)
- Frontend: http://localhost:5174

### Host dev (backend + frontend on the host, Postgres in Docker)

Use this on machines behind a TLS-inspecting proxy so outbound HTTPS is verified
against the OS trust store:

```sh
./scripts/dev-host.sh
```

Trigger the daily rebalance manually against a host backend:

```sh
./scripts/run-rebalance.sh
```

Trigger the weekend crypto-only rebalance manually (rebalances just the crypto
sleeve of each session; equities stay frozen):

```sh
./scripts/run-crypto-rebalance.sh
```

Analyse a database dump (e.g. a QA backup's `database-cadence.dump`). It restores the
dump into a throwaway Postgres container, prints a Markdown report (performance vs
benchmark, churn, refused orders, idle bots, data freshness, …) and removes the container.
`--days` sets the look-back window (default 14), `--out` writes the report to a file and
`--keep` leaves the container up for ad-hoc SQL. The report holds real data, so keep it
outside the repository:

```sh
./scripts/analyse-dump.py cadence-qa-2026-12-22.dump --out /tmp/qa-report.md
```

## Universes and watchlist

| Universe | Follows | Target size | Benchmark | Lists of the index stocks | Fund in portfolio backtests |
|---|---|---|---|---|---|
| S&P 500 | S&P 500 | 55–400 stocks | S&P 500 | Wikipedia, SPY | SPY |
| S&P MidCap 400 | S&P MidCap 400 | 55–300 stocks | S&P MidCap 400 | Wikipedia, MDY | MDY |
| S&P SmallCap 600 | S&P SmallCap 600 | 55–300 stocks | S&P SmallCap 600 | SLYG with SLYV, SPSM | IJR |
| Crypto | no index | no target | – | – | – |

- Each stock universe has its own target, pins and monthly update. The S&P MidCap 400 and the
  S&P SmallCap 600 are empty until an admin sets a target on the Assets page.
- Crypto is a universe of its own. It has no monthly update: assets are added by
  hand or with "Recommend assets". The stock universes contain only stocks.
- A stock can be in several lists. Its prices and fundamentals are stored once. It is deleted when it is
  in no list any more. Crypto is only in the Crypto universe.
- A portfolio uses exactly one stock universe, chosen when it is built and fixed afterwards. Portfolios from
  before this choice use the S&P 500. An AI portfolio for stocks and crypto also uses the Crypto universe,
  and a crypto-only portfolio uses only that one.
- A portfolio sells a stock that left a universe only if none of the portfolio's own lists still has it.
- There is **one watchlist** for all portfolios, and its **reference index is the S&P 500**: its size is a
  percentage of the S&P 500 universe, and a watchlist stock that joins the S&P 500 moves to that universe.
  Portfolios of the other stock universes that include the watchlist then sell the stock.
- Trading bots can use stocks of all stock universes, or all stocks of one. Orchestrators use the S&P 500.

## Rules-based portfolios

With `RULES_PORTFOLIOS_ENABLED=true`, "New portfolio" asks who manages the portfolio. The choice is
made once and cannot be changed later:

| Kind | Who decides | When it trades | Needs |
|---|---|---|---|
| AI (preselected) | an AI model | on the chosen rebalance cadence | AI and Alpaca keys |
| Rules with indicators | ranking, trend check and confirmation | daily, weekly or monthly (preselected) | Alpaca keys |
| Rules without indicators | ranking only | daily, weekly or monthly (preselected) | Alpaca keys |

The rules are the ones described under *Portfolio backtests* below: *with indicators* is the main
variant, *without indicators* the variant of that name.

- **Timing:** a new portfolio starts in cash and buys at the next scheduled rebalance (09:35 ET on
  trading days). After that a daily portfolio trades every trading day, a weekly one at the first
  rebalance of each calendar week and a monthly one at the first rebalance of each calendar month.
  The schedule cannot be changed later. "Rebalance now" works at any time while the market is open
  and counts as the rebalance of that week or month.
- **Watchlist:** with "Include watchlist assets" (off, fixed after the build) the rules also rank the
  watchlist stocks that pass the price, turnover and market cap criteria. The history criterion does
  not matter, but a stock needs about a year of prices to be ranked. This also applies to universe
  stocks, so a young stock that moves from the watchlist to the portfolio's universe is not sold for
  its age. Backtests use eligible universe stocks only.
- **Prices:** split-adjusted SIP closes from Alpaca up to the trading day before. If they cannot be
  loaded, or fewer than 80% of the eligible universe stocks can be ranked, the run fails without any
  order and the portfolio stays due. Watchlist stocks do not count in this share.
- **Same as for AI portfolios:** churn control, stop-loss, savings plan, benchmark, capital increase,
  snapshots and closing. The stop-loss was not part of the backtest. Churn control starts with a
  minimum holding period of 0 days instead of 5, because the backtested rules have none.
- **Not available:** crypto, AI signals, risk guardrails, and changing the model or the asset scope.
  The capital must be at least 5,000 USD.
- **Run page:** each rebalance shows the full ranking, the indicator values and the reason for every
  purchase, sale and kept stock.
- **Switch:** building needs the switch and is never offered with live money. Existing rules-based
  portfolios stay managed after it is turned off.

With monthly decisions, the rules passed 4 of the 6 checks of their backtest in QA. In the comparison
of schedules, daily decisions returned more than monthly ones with indicators (496% against 428%) and
less without (691% against 812%).

## Backtests

With `BACKTESTS_ENABLED=true` the sidebar shows "Backtests". A bot backtest takes presets, bar sizes,
stocks and a period, and simulates every combination with the live bots' rules. A portfolio backtest
(below) tests one fixed rule system. Neither places orders. While the switch is off, the menu entry
is hidden and `/api/v1/backtests` answers 404.

- **Prices** come from Alpaca (split-adjusted, IEX or SIP) with the user's own API keys. They are
  stored in the database, so later runs download only missing days.
- **Two periods:** combinations are ranked by the selection period. The test period (by default the
  last 30%) is simulated separately and shows whether a good result held on unused days.
- **Limits of the results** are listed with every run. The most important one: only today's stock
  list is tested, so delisted companies are missing and results look better than they were.
- **One run at a time**, in its own low-priority process. `BACKTEST_MAX_BAR_EVALUATIONS` rejects
  runs that are too large.

"Download report" saves a succeeded run as a ZIP:

| File | Content |
|---|---|
| `report.md` | summary, ranking, limits and a description of the files |
| `settings.json` | every setting of the run, including the presets' parameters |
| `results.csv` | all figures, one row per combination and period |
| `trades.csv` | every simulated trade |
| `daily_values.csv` | value per trading day of each combination and both buy-and-hold comparisons |
| `data_coverage.csv` | the price bars found per stock |

### Portfolio backtests

A portfolio backtest answers one question: would portfolios that follow technical indicators instead
of an AI have done well enough to offer them? It uses daily prices of all stocks of one universe that
are eligible today, at least 30. Decisions are made after the last close of each month, and orders fill at the
next open. The rules live in `backend/src/cadence/portfolio_rules/rules.py`:

1. **Rank** the stocks by their return from 252 to 21 trading days ago. The portfolio aims for 10% of
   the ranked stocks, at least 5.
2. **Sell** a held stock that fails the long-term trend check (close above the 200-day average,
   50-day average above the 200-day average, 200-day average not lower than 20 trading days ago) or
   whose rank is worse than twice the number of positions.
3. **Keep** the best-ranked of the other held stocks, up to the number of positions.
4. **Buy** for the free places, in ranking order and within the same rank limit, stocks that pass the
   trend check and the confirmation: MACD histogram above 0, RSI above 50, and a higher close than
   120 trading days ago.
5. **Weight** every position equally. Places that no stock qualifies for stay in cash.

Cash reserve (`REBALANCE_CASH_BUFFER_PCT`), drift band and minimum trade are those of the live
portfolios. There is no take-profit, stop-loss or drawdown stop.

Each run simulates four fixed variants: *main* (the rules above), *broader* (20% of the ranked
stocks), *shorter look-back* (return from 126 trading days ago) and *without indicators* (only the
ranking decides). They are compared with equal weights of all stocks and with SPY, or with MDY for the
S&P MidCap 400 and IJR for the S&P SmallCap 600. Main and equal weights are also simulated at 10 bps slippage.

For comparison, *main* and *without indicators* are also simulated with **weekly** decisions (after
the last close of each calendar week) and **daily** ones (after every close), and with every schedule
at 10 bps slippage. The result lists monthly, weekly and daily below each other. This is information:
the checks use monthly decisions. Comparing several schedules makes a lucky result more likely, so
another schedule is only worth considering if it returned more than the monthly one of the same
version in both halves of the period and at 10 bps slippage. Runs from before this comparison existed
are shown without it.

The result shows six **decision checks**. The rules should

1. return more than equal weights over the whole period,
2. return more than equal weights in both halves of the period,
3. return more than SPY (MDY for the S&P MidCap 400, IJR for the S&P SmallCap 600) over the whole period,
4. have a largest drawdown at most 10 percentage points deeper than that of equal weights,
5. return more than equal weights when both pay 10 bps slippage,
6. return more than equal weights in the broader and in the shorter look-back variant too.

Only a run with the default settings counts for the decision about live portfolios. The effect of the
indicators (main minus without indicators) is shown for information and is not a check.

- **Period:** at least 12 months, ending before today. SIP prices allow a start from 2017-02-01, IEX
  prices from 2021-08-02, because the ranking needs a year of earlier prices.
- **Capital:** at least 5,000 USD.
- **Limits of the results:** today's stock list is used for the whole period, which favours stocks
  that did well and flatters the ranking in particular. Dividends are missing and cash earns no
  interest. The period can reject the rules, but it cannot prove them.

The report ZIP of a portfolio run contains:

| File | Content |
|---|---|
| `report.md` | checks, effect of the indicators, schedule comparison, figures, limits and a description of the files |
| `settings.json` | every setting of the run, including the rules' parameters |
| `figures.csv` | all figures, one row per simulation |
| `daily_values.csv` | value of each simulation at each close |
| `rankings.csv` | every stock on every decision day of the monthly variants, with its checks and the decision |
| `orders.csv` | every simulated order; without a price it was skipped |
| `data_coverage.csv` | the price bars found per stock |

## Environment variables

Configured via the root `.env` (see `.env.example`):

- `DATABASE_URL`, `TEST_DATABASE_URL`, `CORS_ORIGINS`
- AI recommender: `OPENAI_API_KEY`, `WEB_SEARCH_PROVIDER` (`serpapi` default |
  `serper`), `SERP_API_KEY`, `SERPER_API_KEY`, `RECOMMENDER_MODEL`,
  `RECOMMENDER_STUB`
- AI portfolio / Alpaca: `AI_PORTFOLIO_MODEL` (the default model for new
  sessions; each session freezes a model chosen from the fixed catalog at build
  time), `ALPACA_API_KEY`, `ALPACA_SECRET_KEY`, `ALPACA_PAPER`, `ALPACA_STUB`
- AI gateway / cost tracking: `LITELLM_BASE_URL`, `LITELLM_API_KEY` (optional —
  route agent calls through a LiteLLM proxy; empty disables and calls go direct),
  `LITELLM_DATABASE_URL` (optional — the LiteLLM spend-log database that powers
  the dashboard's per-portfolio AI cost; empty hides the cost figures)
- Rules-based portfolios: `RULES_PORTFOLIOS_ENABLED` (default `false`; never offered with live money)
- Backtests: `BACKTESTS_ENABLED` (default `false`), `BACKTEST_MAX_BAR_EVALUATIONS` (default
  60000000; presets × stocks × bars)
- Daily rebalance trigger: `REBALANCE_CRON_TOKEN` (plus `CRON_TZ` /
  `REBALANCE_SCHEDULE` for the cron sidecar)
- Weekend crypto-only rebalance: `CRYPTO_REBALANCE_SCHEDULE` (default
  `35 9 * * 6,0` — Sat/Sun just after the weekday open time; crypto trades 24/7,
  so the sidecar POSTs `/ai-portfolio/rebalance-crypto-daily` to rebalance each
  session's crypto sleeve while the US equity market is closed)
- End-of-day snapshot + P&L report: `SNAPSHOT_SCHEDULE` (default `15 16 * * *` —
  16:15 ET **every day, including weekends**; the sidecar POSTs
  `/ai-portfolio/snapshot-daily` to record each session's value snapshot and send
  its P&L report. Running on weekends captures weekend crypto moves in the NAV
  series so Saturdays/Sundays are not gaps)
- Order reconciliation: `RECONCILE_SCHEDULE` (default `25 16 * * *` — the sidecar
  POSTs `/ai-portfolio/reconcile-daily` to refresh every AI session's non-terminal
  order statuses/fills from the broker; idempotent)
- Daily-run learning snapshots: `LEARNING_SNAPSHOT_SCHEDULE` (default
  `30 16 * * *` — **after** the value snapshot and the reconcile; the sidecar POSTs
  `/ai-portfolio/daily-run-snapshot` to assemble the per-session learning rows the
  rebalance agent reads back when learning feedback is enabled).
  **One-time backfill** of days before the job existed, run after the first
  reconcile (idempotent upserts; active sessions only; a day without a value
  snapshot is skipped) —
  `docker compose exec backend python -c "from datetime import date, timedelta as t; from cadence.database import SessionLocal; from cadence.ai_portfolio.service import assemble_daily_run_snapshots as a; s=SessionLocal(); start=date(2026,9,16); [print(d, len(a(s, as_of=d))) for d in (start + t(n) for n in range((date.today() - start).days))]"`
- Stop-loss scan: `STOP_LOSS_SCHEDULE` (default `*/5 9-16 * * 1-5` — every 5
  minutes in US market hours; the sidecar POSTs `/ai-portfolio/scan-stop-losses` to
  fully exit positions of opted-in sessions that fell below
  `avg_cost × (1 − stop_loss_pct)`)
- Savings-plan payments: `SAVINGS_PLAN_SCHEDULE` (default `0 9 * * *` — 09:00 every
  day, **before** the 09:35 rebalances; the sidecar POSTs `/savings-plans/book-due`
  to book each due AI-portfolio savings-plan payment as a capital contribution, or
  skip it when the account lacks free capital. It places no orders: the cash is
  invested at the portfolio's next scheduled rebalance; idempotent per due date)
- Weekly watchlist update: `WATCHLIST_UPDATE_SCHEDULE` (default `30 10-15 * * 1-5` —
  hourly from 10:30 to 15:30 ET on weekdays; the sidecar POSTs `/watchlist/update-due`).
  An admin sets the target size on the Watchlist page (1–50% of the S&P 500 universe, off
  by default). The first run in a calendar week with an open market removes stocks that
  fail the price or turnover criteria or can no longer be traded, reaches the target
  size, and replaces up to 20% of it with better stocks. A removed stock is not added
  again for 90 days. All portfolios holding a removed stock sell it right away, whatever
  their rebalance schedule; the stock is deleted once nobody holds it. A successful
  update of the S&P 500 universe is followed by one more watchlist update at the next run,
  because stocks move from the watchlist to the universe. The other runs only retry sales
  that were not possible before, and a failed update on the next day.
  Every update is listed on the Runs page with the added and removed stocks and the
  reasons. While a target size is set, "Discover emerging companies" is disabled
- Monthly universe update: `UNIVERSE_UPDATE_SCHEDULE` (default `15 10-15 * * 1-5` —
  hourly from 10:15 to 15:15 ET on weekdays; the sidecar POSTs `/universe/update-due`).
  An admin sets the target number of stocks of each stock universe on the Assets page (S&P 500
  55–400, S&P MidCap 400 and S&P SmallCap 600 55–300, off by default) after a preview of the
  changes. Each run carries out at most one update, in the order S&P 500, S&P MidCap 400,
  S&P SmallCap 600, so with all three due they follow each other hour by hour. The first run in a calendar month with an open market aligns the
  universe with its index: it removes stocks that are not in the index and fills each
  sector with the largest eligible companies up to its share. The shares follow the
  number of companies per sector in the index, with at least 5 stocks each. Sectors above
  their share lose at most 5% of the target per update. A pinned stock is never removed;
  stocks added by hand while a target is set are pinned. Crypto is not changed. A
  watchlist stock moves to the universe when it is in the S&P 500; one that is in the
  S&P MidCap 400 or the S&P SmallCap 600 stays on the watchlist and can be in both. Portfolios holding a removed
  stock sell it right away unless another of their lists still has it; trading bots keep
  their stocks. The members of the S&P 500 and the S&P MidCap 400 come from the lists on
  Wikipedia, checked against the holdings files of the SPY and MDY funds. Those of the
  S&P SmallCap 600 come from the holdings files of SLYG and SLYV, which together hold the
  index, checked against SPSM; their sectors come from Wikipedia and, for stocks missing
  there, from the market data provider. If one of them cannot be loaded or they differ too much, nothing
  changes and the update is tried again on the next trading day. Every update is listed
  on the Runs page. While a universe has a target, "Recommend assets" is disabled for it,
  and AI portfolios add no stocks to it; crypto still joins the Crypto universe. While the
  S&P 500 has a target, the watchlist update skips stocks that are in that index
- Quarterly fundamentals refresh: `FUNDAMENTALS_SCHEDULE` (default
  `0 6 1 1,4,7,10 *` — 06:00 ET on the 1st of Jan/Apr/Jul/Oct; the sidecar POSTs
  `/assets/fundamentals/refresh` to re-fetch SEC EDGAR fundamentals for **every
  stock asset** so stored figures track quarterly filings. New stocks also get
  fundamentals fetched on creation, so this job keeps existing stocks current).
  **One-time backfill:** after first deploying this job, invoke the endpoint once
  to populate stocks that predate it —
  `curl -fsS -X POST -H "X-Cron-Token: $REBALANCE_CRON_TOKEN" \
  http://<host>/api/v1/assets/fundamentals/refresh` (the same call the cron makes;
  re-running is safe — it re-fetches and upserts)
- Technical indicators: `INDICATORS_SCHEDULE` (default `0 5 * * 1-5` — 05:00 ET on
  weekdays; the sidecar POSTs `/technical-indicators/runs` to precompute technical
  indicators over the whole universe before the market-open rebalance so the trend
  gate reads fresh snapshots)
- Price-ML signal: `PRICE_ML_SCHEDULE` (default `30 5 * * 1-5` — 05:30 ET on
  weekdays; the sidecar POSTs `/price-ml/refresh` to run the nightly precompute
  over the whole universe **after** the technical-indicators run, training a
  pooled gradient-boosted classifier of each asset's forward-return sign and
  caching its direction signal). Tuning knobs read by the precompute and the
  rebalance-time annotation: `PRICE_ML_HORIZON_DAYS` (forward-return horizon in
  trading days, default `21`), `PRICE_ML_RETRAIN_DAYS` (retrain cadence, default
  `7`), `PRICE_ML_MIN_BAR_COUNT` (minimum stored daily bars to train/predict,
  default `260`), `PRICE_ML_STALENESS_DAYS` (signals older than this are rendered
  "unavailable", default `7`), `PRICE_ML_SEED` (deterministic-training seed,
  default `42`), `PRICE_ML_MODEL_VERSION` (schema version gating the cache,
  default `price-ml-v1`), and `PRICE_ML_MODEL_DIR` (cached model artifact
  directory, default `var/price_ml`)
- News sentiment: `SENTIMENT_SERVICE_URL` (base URL of the sentiment-scoring
  sidecar; **empty — the default — disables the feature entirely**, so every
  ticker degrades to "unavailable" and the signal is opt-in via deployment
  config. Docker Compose wires this to the `sentiment-service` container). Tuning
  knobs read at rebalance time for sessions opted into the signal:
  `SENTIMENT_SERVICE_TIMEOUT_SECONDS` (per-request timeout, default `10`),
  `SENTIMENT_WINDOW_DAYS` (trailing news window, default `3`),
  `SENTIMENT_RECENCY_HALFLIFE_DAYS` (recency weighting half-life, default `1.5`),
  `SENTIMENT_NEUTRAL_BAND` (neutral classification band around the weighted
  positive−negative aggregate, default `0.15`), `SENTIMENT_MAX_ARTICLES` (max news
  items scored per ticker per window, default `50`), and `ALPACA_NEWS_BASE_URL`
  (Alpaca News API source, reuses the Alpaca credentials)
