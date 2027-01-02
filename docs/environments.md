# Environments: DEV, QA, PRD

Cadence runs as up to three independent deployments. Each has its own checkout of the
repository and its own `.env`; the `.env` fully describes the environment — its name, Alpaca
mode, ports, keys, schedules and its compose project (`COMPOSE_PROJECT_NAME`). Different project
names keep containers, images, database volumes and networks apart, and separate checkouts let
each environment run a different version. Never change `COMPOSE_PROJECT_NAME` on an existing
environment: a new name means a new, empty database volume.

| | DEV | QA | PRD |
|---|---|---|---|
| Purpose | try new versions, break things | run released versions against the real market | trade real money |
| Brokerage | Alpaca **mocked** (`ALPACA_STUB=true`, no keys) | Alpaca **paper** account | Alpaca **live** account, `ALPACA_ALLOW_LIVE=true` |
| Header badge | `DEV · Mock` (blue) | `QA · Paper` (grey) | `PRD · Live` (red) |
| AI keys | separate low-budget key | normal key | separate key with its own budget |
| Daily AI jobs | parked (manual runs only) | on | on |
| Backtests (`BACKTESTS_ENABLED`) | off; on only to try the feature with made-up prices | on | off |
| Rules-based portfolios (`RULES_PORTFOLIOS_ENABLED`) | off; on only to try the feature with made-up prices | on | off |
| Version | `main` | head of the latest `release/2026.N` or fix branch `release/2026.N.P` | a tag `v2026.N.P` |
| Host | the Pi, next to QA; stop it when idle | the Pi | own host preferred; never next to a running DEV |
| Data | disposable | kept | kept and backed up |
| Directory | `~/apps/cadence-dev` | `~/apps/cadence` | `~/apps/cadence-prd` |
| `COMPOSE_PROJECT_NAME` | `cadence-dev` | `cadence` | `cadence-prd` |
| Address (Caddy HTTPS) | `https://<pi>:9443` | `https://<pi>:8443` | `https://<domain>` |
| Published ports (db / LiteLLM; backend / frontend on 127.0.0.1 only) | 5436 / 4001; 8003 / 5175 | 5435 / 4000; 8002 / 5174 | only the HTTPS entry point |
| Grafana (`logging` profile, 127.0.0.1 only; see *Logs*) | 3001 | 3000 | 3000 |

The environment and its verified account type are always visible in the header badge
(`GET /api/v1/system/environment`). A mismatch between the configured and the real Alpaca
account, or a live account without `ALPACA_ALLOW_LIVE=true`, blocks every order.

## Branching and promotion

1. Everything merges to `main`; DEV runs `main`.
2. When `main` is good on DEV, cut `release/2026.N` from it; QA switches to that branch.
   `N` is a running number, one higher than the previous release branch (`2026.12`, `2026.13`,
   …); it is not a month. The `2026.` prefix stays fixed so branches and tags sort in order.
3. A release branch is frozen once QA runs it: nothing is committed on it afterwards. A fix
   found on QA goes onto a new fix branch `release/2026.N.P`, cut from the latest branch of that
   release (`release/2026.N` for the first fix, then `release/2026.N.1`, …). QA moves to the fix
   branch, and the fix is merged back to `main`. No new features on release or fix branches.
4. Production release: tag the head of the branch QA has been running — `v2026.N.0` for
   `release/2026.N`, `v2026.N.P` for `release/2026.N.P` (`git tag -a`). Tags are immutable; PRD
   checks out tags only.
5. Hotfix: next fix branch `release/2026.N.P+1` → QA → tag `v2026.N.P+1` → PRD.
6. Next cycle: cut a new release branch from `main`; QA moves to it; the old release's branches
   end once PRD has moved on.

Lockfiles (`backend/uv.lock`, `frontend/package-lock.json`) make the same commit rebuild the same
software. Database migrations run when the backend starts, so PRD runs exactly the migrations QA
already ran on that release; test risky migrations on QA against a copy of PRD data first.

## HTTPS and login

Each environment is reached only through its Caddy HTTPS entry point (`CADENCE_HOSTNAME`,
`CADDY_HTTPS_PORT`, `CADENCE_PUBLIC_URL` in `.env`). Caddy routes `/auth` to Keycloak, `/api` and
`/health` to the backend and everything else to the frontend; the frontend and backend ports
are bound to `127.0.0.1` (host-local debugging only). HTTPS is required: the login (OIDC
authorization code + PKCE) needs browser APIs that only exist on HTTPS pages.

**Trust Caddy's certificate (once per device and environment).** Caddy issues certificates from
its own local certificate authority, kept in the `caddy_data` volume:

```sh
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./cadence-<env>-root.crt
```

`CADENCE_HOSTNAME` may be a host name (e.g. `raspberrypi.local`) or the Pi's IP address. An IP
avoids depending on `.local` name resolution (and its IPv6 quirks); give the Pi a fixed address
in your router then (a DHCP reservation), because the certificate and Keycloak's allowed
addresses are tied to it. Changing `CADENCE_HOSTNAME` on an existing environment also requires
updating the `cadence-web` client's redirect URIs and web origins in Keycloak (realm import runs
only on the first start) — on DEV simply recreate it with `docker compose down -v`.

Install that file as a trusted root certificate on each device (macOS: Keychain Access → System →
import, set "Always Trust"; iOS: open it, then Settings → General → About → Certificate Trust
Settings; Windows: "Trusted Root Certification Authorities"). Until then the browser warns once.
Do not delete `caddy_data`, or every device has to trust a new certificate.

**Users and roles (Keycloak realm `cadence`).** `viewer` reads; `trader` also acts on
portfolios, bots and orchestrators; `admin` also uses the Admin page and manages the shared asset
data (universe, watchlist discovery, asset recommendations). New users get no role until one is assigned. Set `CADENCE_ADMIN_USERNAME` /
`CADENCE_ADMIN_PASSWORD` before the first start to have your admin created once (you choose a new
password at the first login); otherwise create users in the Keycloak admin console
(`<CADENCE_PUBLIC_URL>/auth/admin`, logging in with `KEYCLOAK_ADMIN`). Each environment has its
own Keycloak and users.

**Data ownership.** Every portfolio, paper-trading session, AI run, bot and orchestrator
belongs to one user. Users see and change only their own; admins can also view everyone's (the
"All users" switch on the lists) but cannot change other users' objects. The asset universe and
watchlist are shared. Each user trades and runs the AI on their own keys (see *API keys* below).

Data created before accounts existed belongs to a *legacy owner*. Set `CADENCE_LEGACY_OWNER` to
your Keycloak username **before** deploying the release that introduces ownership; the migration
assigns all existing data to the legacy owner, and your first login links it to you (once). Deploy
order: set `CADENCE_LEGACY_OWNER` in `.env` → deploy (migrations run) → log in as that user first.
Anyone else logging in first just gets a new, empty account. Without auth (`AUTH_ENABLED=false`)
every request acts as the legacy owner.

**API keys (bring your own keys).** Every user enters their own provider keys under **Settings**:
Alpaca (needed to trade), OpenAI and/or Anthropic (each model needs its provider's key), Serper or
SerpAPI (AI web research) and optionally Pushover. Without keys a user can browse but not trade or
run the AI; actions answer "Add your keys in Settings". Their portfolios, bots, orchestrators and
scheduled jobs use only their own keys. Admins also edit the **platform keys** on the Admin page,
which only the shared jobs use (asset recommendations, the weekly watchlist
update, the monthly updates of the stock universes, asset lookups, bot summaries, the market clock). The watchlist
update needs the platform's Alpaca keys and the key of the recommender model's provider, the universe
updates only the Alpaca keys. The result of each goes to the Pushover keys of the admin who last set its
target, a portfolio's sales to those of the portfolio's owner. The universe updates also need outgoing
HTTPS to `en.wikipedia.org` and `www.ssga.com`. An hourly run carries out at most one update, in the
order S&P 500, S&P MidCap 400, S&P SmallCap 600. The watchlist is updated once a week and once more after each update of the
S&P 500 universe. The deployment's paper/live mode (`ALPACA_PAPER`,
`ALPACA_ALLOW_LIVE`) stays in `.env`; a user's Alpaca keys must match it. Alpaca keys can't be
changed while the user still has an open portfolio, an active bot or orchestrator.

Stored keys are encrypted with `CADENCE_SECRETS_KEY`:

- Generate it once per environment and put it in `.env` **before** deploying the release:
  `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
  (or `docker compose run --rm backend python -c …` on the Pi).
- **Back it up** with the database backup, but stored separately. Without it the stored keys
  can't be read: the backend refuses to start, and the keys must be entered again.
- Rotation: set `CADENCE_SECRETS_KEY=<new>,<old>`, restart, re-save the keys (Settings / Admin),
  then remove the old key.

Upgrading an environment that still has keys in `.env`:

1. Back up the database; add `CADENCE_SECRETS_KEY` to `.env`.
2. Deploy. On its first start the backend copies the provider keys from `.env` once into the
   legacy owner's key set (Pushover included) and the platform key set, so existing portfolios
   and bots keep trading on the same Alpaca account. The log says so; it never runs again.
3. Check Settings (as the legacy owner) and the Admin page's platform keys, then remove
   `ALPACA_API_KEY`/`ALPACA_SECRET_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`,
   `SERP_API_KEY`/`SERPER_API_KEY` and `PUSHOVER_*` from `.env`. LiteLLM no longer holds any
   provider key: every AI request carries its user's key.
4. Rollback: the previous release still reads the `.env` keys, so roll back before step 3 (the
   migration's downgrade drops the stored keys).

**Existing database volume** (QA): create Keycloak's database once before the first start with
it — `docker compose exec db createdb -U cadence keycloak`. A fresh volume (new DEV) gets it
automatically.

**Going public later:** point a domain at the host, set `CADENCE_HOSTNAME` to it, remove
`tls internal` from `caddy/Caddyfile` and publish ports 80/443 — Caddy then obtains and renews
publicly trusted certificates by itself.

## DEV

First time:

```sh
cd ~/apps
git clone git@github.com:nschwinning/cadence.git cadence-dev
cd cadence-dev
cp .env.dev.example .env      # fill in: hostname/URL, AI + search keys, cron token,
                              # Keycloak admin, optional Cadence admin seed
docker compose up -d --build --wait
```

Then trust DEV's Caddy certificate (see above) and open `https://<pi>:9443`.

- Update: `git pull && docker compose up -d --build --wait`
- Pause (keeps data): `docker compose stop` — resume with `docker compose start`
- Reset (wipes DEV's database): `docker compose down -v`

DEV's `.env` must never contain Alpaca keys. With the stub on, Cadence makes no Alpaca call at
all (orders, positions, quotes, market clock, tradability checks, bot bars and news), and without
keys nothing could reach a real account even by mistake. DEV adds roughly 1–1.5 GB of RAM while
running — stop it when you are not testing.

## QA

QA's `.env` sets `COMPOSE_PROJECT_NAME=cadence` (the name it has always used, so adding the line
changes nothing). QA follows the latest branch of the current release (`release/2026.N`, or
its newest fix branch `release/2026.N.P`):

```sh
cd ~/apps/cadence
git fetch && git switch release/2026.N.P && git pull --ff-only
docker compose up -d --build --wait
```

Moving QA to a fix branch or the next release is a deliberate change of the branch name. Never
deploy QA from `main`.

**Going back from the release with the S&P SmallCap 600** (2026.23) needs a database downgrade like any
release with migrations, and is only possible while that universe has no target and no stocks, and no
portfolio, bot or orchestrator, including closed ones, uses the benchmark S&P SmallCap 600. An older
version cannot read any of these: the affected pages fail. Fix problems with a new release instead.

**Backtests** are switched on only here: set `BACKTESTS_ENABLED=true` in QA's `.env` and recreate the
backend (`docker compose up -d backend`). A run uses one CPU core at low priority, one run at a time.
If the bots' 5-minute checks fall behind while one is running, cancel it and lower
`BACKTEST_MAX_BAR_EVALUATIONS`. The downloaded price bars are left out of
`scripts/backup-cadence.sh`, because they can be downloaded again; runs and results are included.

A **portfolio backtest** shares that queue and priority. It loads daily bars only, so
`BACKTEST_MAX_BAR_EVALUATIONS` does not apply to it. Its default settings use SIP prices since
2017-02-01. Only a run with these defaults counts for the decision about live rules portfolios; its
rules, six checks and report files are described in the README under *Portfolio backtests*.

Every portfolio backtest also simulates weekly and daily decisions. The daily ones need the indicators
of all stocks for every trading day, about 2,500 days with the default settings instead of about 120.
Such a run took about 43 minutes in QA with 130 stocks (13 on a development machine); other backtests
wait until it ends. While it runs, the page shows the month being simulated and
"0 of 17 simulations", because all results are stored together at the end. It can be cancelled at any
time.

**Rules-based portfolios** are offered with paper money only: set `RULES_PORTFOLIOS_ENABLED=true` in
QA's `.env` and recreate the backend. Turning it off again only hides the choice in "New portfolio";
existing rules-based portfolios keep trading until they are closed. The README describes them under
*Rules-based portfolios*.

## Logs

**Settings** (in `.env`, read by the backend at start):

- `LOG_LEVEL`: `DEBUG`, `INFO` (default), `WARNING` or `ERROR`.
- `LOG_FORMAT`: `text` (default) or `json`, one JSON object per line. Use `json` whenever the log
  store below runs.
- `BACKEND_RELOAD`: `true` restarts the backend on every source change. DEV only; QA and PRD
  leave it unset (off), so the backend restarts only on `docker compose up`.

Every container's log is rotated at 10 MB × 3 files, so logs cannot fill the disk. Read them with
`docker compose logs <service>`. The scheduler (`docker compose logs cron`) writes one line when
each job starts and one when it ends:

```
2026-12-21T16:15:00-0500 job=snapshot start request_id=cron-snapshot-1797887700
2026-12-21T16:15:04-0500 job=snapshot ok status=200 duration=4s
2026-12-21T16:25:00-0500 job=reconcile FAIL status=500 duration=1s detail=<first 200 bytes>
```

`status=timeout` means the job ran past its time limit. The `request_id` also appears on the
backend's lines for that request.

**Log store (optional `logging` profile).** Loki keeps the environment's container logs for 14
days, and Prometheus its containers' CPU and memory for 14 days (at most 1 GB). Alloy collects
both (only this compose project's containers, labelled `environment`, `service` and, for logs,
`level`), and Grafana shows them and sends alerts. Each environment that enables it runs its own
stack, which costs about 0.8–1 GB of RAM: on the Pi, enable it on QA, and on DEV only while you
need it. To enable it, add to `.env`:

```sh
COMPOSE_PROFILES=logging          # or pass --profile logging to every docker compose command
LOG_FORMAT=json
GF_SECURITY_ADMIN_PASSWORD=<a strong password>
```

then `docker compose up -d --build --wait` as usual (the deploy script needs no change).

- **Admin password.** Grafana refuses to start without `GF_SECURITY_ADMIN_PASSWORD`; it is only
  required with the profile. It is applied on Grafana's **first** start only. To change it later:
  `docker compose exec grafana grafana cli admin reset-admin-password '<new>'`.
- **Access.** Grafana listens on `127.0.0.1:${GRAFANA_PORT}` only (QA 3000, DEV 3001). From your
  computer: `ssh -L 3000:127.0.0.1:3000 <pi>`, then open `http://localhost:3000` and log in as
  `admin`. Anonymous access and sign-up are off. The dashboard is *Cadence → Cadence*: overview
  tiles (errors, warnings, failed jobs, orders, bot fills, order problems, kill-switch trips,
  Alpaca outages), scheduled-job runs with a per-job table, trading activity and bot ticks, API
  status codes and failing endpoints, LLM agent runs, quote failures, and log panels with a
  *Search* box (paste a request id to follow one request). Panels work with either `LOG_FORMAT`.
  *Cadence → Cadence resources* shows CPU (100% = one core) and memory per service, and memory as
  a share of each service's `mem_limit`, with out-of-memory kills.
- **Memory on the Pi.** The memory panels need the kernel's memory accounting. If they stay
  empty and `docker info` warns "No memory limit support", add `cgroup_enable=memory
  cgroup_memory=1` to `/boot/firmware/cmdline.txt` and reboot (without it, `mem_limit` has no
  effect either).
- **Alerts** (folder *Cadence*):
  - any `ERROR` or `CRITICAL` line from an application service in the last 5 minutes (not
    Grafana, Loki or Alloy themselves);
  - any cron job `FAIL` in the last 5 minutes;
  - no `ok` line for the daily `snapshot`, `reconcile` or `bot-snapshot` job in 26 hours.
    `bot-snapshot` runs on weekdays only, so its alert is muted from Saturday until Monday
    17:00 ET.

  The 26-hour alerts stay quiet until the store has held scheduler lines for more than a day,
  so enabling the profile (or deleting its data) does not page before each job has run.
- **Levels.** The `level` label (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`) comes from each
  line's own level field: the JSON `level`, `level=` in Grafana/Loki/Alloy lines, or the level word
  near the start of a text line. A message that merely mentions "ERROR" is not an error. Grafana
  itself logs at `warn`, and the log stack's known harmless errors (cancelled dashboard queries,
  Loki's start-up "empty ring") are dropped. The dashboard's error, warning and search panels
  show the application only; the log stack's own lines remain searchable in *Explore*.
- **Notifications** go to Pushover, using `GRAFANA_PUSHOVER_USER` / `GRAFANA_PUSHOVER_TOKEN`, or
  `PUSHOVER_USER` / `PUSHOVER_TOKEN` when those are blank. With neither set, alerts show only in
  Grafana's *Alerting* page. Use a separate Pushover application per environment so a QA alert
  can't be mistaken for PRD's.
- **Turning it off:** remove `COMPOSE_PROFILES=logging` and run
  `docker compose --profile logging down`, then `docker compose up -d --wait`. To delete its data:
  `docker volume rm <project>_lokidata <project>_alloydata <project>_promdata <project>_grafanadata`
  (e.g. `cadence_lokidata`). Never use `down -v` for this: it also deletes the database volume.
- Alloy reads the Docker socket, `/sys` and `/var/lib/docker` (all read-only), which gives it
  read access to every container on the host; it keeps only this project's, and the profile is
  opt-in for that reason.

## PRD (not set up yet)

Same as QA in `~/apps/cadence-prd`, checking out a tag (`git checkout v2026.N.P`) with
`ALPACA_PAPER=false`, the live keys and `ALPACA_ALLOW_LIVE=true`. Leave `BACKTESTS_ENABLED` and
`RULES_PORTFOLIOS_ENABLED` at `false`; rules-based portfolios are never offered with live money anyway.

### Production-readiness checklist

PRD trades real money only when every box is ticked. Status as of 2026-12-19.

**Infrastructure**

- [x] Keycloak authentication with roles (`viewer` / `trader` / `admin`).
- [x] HTTPS through Caddy (a real certificate if PRD is reachable publicly — see *Going public
      later*).
- [ ] A production frontend build (static files served by Caddy) instead of the Vite dev server.
- [ ] No published database, LiteLLM or backend ports — only the HTTPS entry point. Today the
      database and backend bind to `127.0.0.1`, but LiteLLM (`4000`) listens on all interfaces.
- [ ] Database backups with a **tested restore**: restore a backup into a fresh PRD-like stack,
      start the backend on it, and check the Account page matches the broker.
      `CADENCE_SECRETS_KEY` backed up separately.
- [ ] A separate Pushover target (or a clear `PRD` prefix) so live notifications can't be
      mistaken for QA's.
- [ ] A PRD deploy script that checks out a tag only (`v2026.N.P`), refuses local changes, and
      has a working rollback to the previous tag. Fix the rollback line in the QA deploy script
      first and reuse it.
- [ ] Alerting when the backend or the cron sidecar is down, or a scheduled job fails, beyond
      the health dot on the dashboard: enable the `logging` profile on PRD with its own Pushover
      target, and check that a forced error and a failed job each reach the phone (see *Logs*).
- [ ] `alembic check` reports no drift between the models and the migrations.
- [ ] Version update before going live: bring the container images (Postgres, LiteLLM, Caddy,
      Keycloak, Alpine, Python, Node, Loki, Alloy, Prometheus, Grafana) and the locked backend
      and frontend dependencies (`backend/uv.lock`, `frontend/package-lock.json`) to current, supported
      releases, pinned to exact versions (not floating tags like `caddy:2-alpine`). Read the
      release notes for breaking changes, especially major versions (e.g. Postgres needs a dump and
      restore). Do it on the release that will be promoted, **before** its QA period starts,
      so the 3–4 weeks of QA run on exactly the versions PRD will get.

**Correctness and stability**

- [ ] Feature freeze for the release being promoted: only fix branches (`release/2026.N.P`)
      follow it.
- [ ] At least **3–4 weeks** of QA on that release with no order or recording bugs. Every day
      the daily sync leaves no unresolved orders, and the Account page shows no unexplained
      shortfall, orphan, short or fill drift. The clock restarts with every fix to the order,
      ledger or reconcile paths.
- [x] The Account page never offers Restore or Flatten for a symbol whose difference comes from
      an order Cadence has not recorded yet (it points to *Reconcile now* instead).
- [ ] The full lifecycle has been exercised on the release, including after-hours cases: build,
      daily rebalance, savings-plan top-up, stop-loss, close (refused while the market is
      closed and the portfolio holds stocks), bot entry/exit, orchestrator deploy/retire.

**Live-account rules paper trading hides**

- [ ] Account type decided (cash or margin) and its rules understood. Under $25k, the pattern
      day trader rule limits same-day round trips, which mostly affects bots. In a cash account,
      buying with unsettled sale proceeds can cause free-riding violations, which affects
      sell-then-buy rebalances.
- [ ] Expect worse fills than paper (slippage, partial fills). Review the first live runs' fill
      prices against the quotes the executor used.
- [ ] Separate AI keys with their own budget limits for PRD.

**Rollout**

1. Start with **one AI portfolio on small capital**: no strategy bots, no orchestrator.
2. Run it for a few weeks; compare the Account page with the Alpaca dashboard daily.
3. Then add bots one at a time, watching for day-trading and settlement limits.
4. Raise capital only after a clean month at each step.
