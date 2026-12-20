## MODIFIED Requirements

### Requirement: Market-data freshness for intraday ticks

The strategy-bots subsystem SHALL evaluate strategies on real-time market data that is
current as of the tick: the bars (and the price used for sizing, take-profit,
stop-loss, and drawdown checks) SHALL NOT lag the tick by more than the configured
signal bar timeframe. On the free market-data tier the subsystem SHALL obtain the
tick's bars from the real-time **IEX** feed by selecting that feed **explicitly**, and
SHALL NOT depend for the current tick on the consolidated (SIP) feed, whose most recent
~15 minutes are restricted on the free tier and would otherwise make the tick act on
data staler than the signal interval. The market-data feed SHALL be configurable so a
deployment holding a real-time consolidated-feed subscription can select it instead.

The bars SHALL be the most recent bars available up to the tick, reaching back across
earlier trading sessions as far as the requested count needs: the request SHALL name a
start far enough back to cover that count over weekends and market holidays, so a
strategy's indicators do not restart each trading day. The series MAY span overnight
and weekend gaps.

Because the real-time IEX feed covers a single exchange (a small share of total
volume) and may have no trade in a given interval, the most recent bar MAY be sparse or
missing. The subsystem SHALL treat an absent or stale most-recent bar as "fresh data
unavailable" for that session and SHALL skip the session for that tick — trading no
stale signal and leaving its position and ledger unchanged — rather than acting on data
that violates the freshness bound.

#### Scenario: Tick acts on data current to the cadence

- **WHEN** the tick runner evaluates an active session
- **THEN** the bars and price it uses SHALL be current as of the tick, not lagging by
  more than the configured signal bar timeframe

#### Scenario: Real-time feed is selected explicitly, not the restricted default

- **WHEN** the tick runner fetches bars on the free market-data tier
- **THEN** it SHALL explicitly request the real-time IEX feed and SHALL NOT use the
  consolidated feed whose most recent minutes are restricted

#### Scenario: Missing fresh data skips the session rather than trading stale

- **WHEN** a fresh most-recent bar satisfying the freshness bound is unavailable for a
  session on a tick (for example the IEX feed has no recent trade for the symbol)
- **THEN** the system SHALL skip that session for the tick rather than act on stale
  data, and SHALL leave its position and ledger unchanged

#### Scenario: History reaches back across trading sessions

- **WHEN** the first tick of a trading day runs for a strategy needing more bars than
  the day has produced so far
- **THEN** the bars requested SHALL include the earlier sessions' bars up to the
  required count, and the strategy SHALL be evaluated on that full history

#### Scenario: History covers a weekend

- **WHEN** a Monday tick requests a strategy's required bars
- **THEN** the request's start SHALL reach back past the weekend far enough to return
  the required count

## ADDED Requirements

### Requirement: Per-bot tick decision log

For every active bot a tick evaluates or skips, the system SHALL record one decision record:
the tick time and, per traded symbol and per open position, an outcome and a reason. The
outcomes SHALL distinguish:

- no fresh data for the symbol (or for the whole session, when it was skipped);
- warming up — fewer bars than the strategy requires;
- hold, with the strategy's reason;
- an entry signal and its result: entered, no free position slot, too small for the remaining
  budget or cash, an unresolved earlier order for the symbol, or not filled;
- per open position: take-profit, stop-loss, strategy exit, hold, exit blocked (the account
  holds less), an unresolved earlier order, or not filled;
- the drawdown kill-switch.

Each record SHALL also carry the count per outcome. Recording SHALL NOT change any trading
decision, and a bot whose processing fails SHALL record no decision for that tick (its
failure state records it). Decision records older than 7 days SHALL be deleted by the daily
bot snapshot job.

The system SHALL serve a bot's decision records newest first, paginated, together with the
per-outcome totals over all its retained records. Access SHALL follow the bot's read rules.

#### Scenario: Warm-up is recorded

- **WHEN** a symbol returns fewer bars than the strategy requires
- **THEN** its decision SHALL be "warming up", whatever the strategy returned

#### Scenario: Entry signal without a free slot

- **WHEN** a symbol signals an entry but the bot already holds its maximum number of positions
- **THEN** its decision SHALL be "no free position slot" with the strategy's entry reason

#### Scenario: Entered position

- **WHEN** an entry signal is sized and its order fills
- **THEN** its decision SHALL be "entered"

#### Scenario: Stop-loss exit

- **WHEN** an open position hits its stop-loss and the sell fills
- **THEN** its decision SHALL be "stop-loss"

#### Scenario: Session skipped for stale data

- **WHEN** no traded symbol has fresh data on a tick
- **THEN** one decision record SHALL be written for the bot marking it skipped for no fresh data

#### Scenario: Failed bot records no decision

- **WHEN** processing a bot raises during a tick
- **THEN** no decision record SHALL be written for that bot and tick

#### Scenario: Old decisions are pruned

- **WHEN** the daily bot snapshot job runs
- **THEN** decision records older than 7 days SHALL be deleted and newer ones kept

#### Scenario: Paginated read with totals

- **WHEN** a client reads a bot's decisions with a limit and offset
- **THEN** it SHALL receive that page newest first, the total record count, and the
  per-outcome totals over all retained records

### Requirement: Recent decisions on the bot detail page

The bot detail page SHALL show a "Recent decisions" panel: the per-outcome totals over the
retained window, and the latest ticks newest first with their time and outcome counts. Each
tick SHALL expand to its per-symbol decisions (symbol, outcome, reason). The panel SHALL page
through older ticks and SHALL say so when no decision has been recorded yet.

#### Scenario: Totals explain a quiet bot

- **WHEN** a bot's retained decisions are mostly "warming up"
- **THEN** the panel's totals SHALL show the warming-up count as the largest outcome

#### Scenario: Expanding a tick

- **WHEN** the user expands a tick
- **THEN** the panel SHALL list each symbol's outcome and reason for that tick

#### Scenario: No decisions yet

- **WHEN** the bot has no decision records
- **THEN** the panel SHALL say no decisions have been recorded yet
