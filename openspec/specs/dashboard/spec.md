# dashboard Specification

## Purpose
Gives the user a single at-a-glance summary of the state of their universe, portfolios, and paper-trading activity, so the health and scale of the system is visible without navigating into each area.

## Requirements

### Requirement: Aggregated dashboard metrics

The system SHALL provide a single endpoint returning aggregated metrics across the product: the size and composition of the asset universe (for example counts by category and by sector, and eligible vs. ineligible counts), the number of portfolios, and paper-trading activity (for example the number of active sessions and recent trades). The metrics SHALL be computed from current persisted data.

#### Scenario: Fetch dashboard metrics

- **WHEN** a client requests the dashboard metrics
- **THEN** the system SHALL return the current aggregated counts across assets, portfolios, and paper-trading sessions

#### Scenario: Empty system

- **WHEN** no assets, portfolios, or sessions exist yet
- **THEN** the system SHALL return zeroed metrics rather than an error

### Requirement: Range-scoped dashboard overview

The system SHALL provide a single endpoint returning an aggregated overview of the system scoped to a selected time range, where the range is one of `1D`, `1W`, `1M`, `YTD`, `1Y`, or `Max`. The overview SHALL aggregate over active paper-trading sessions, active **manually created** strategy-bot sessions, and active **bot orchestrators** together. A strategy bot deployed by an orchestrator SHALL NOT be aggregated on its own; it is represented only through its orchestrator, so the orchestrator's free capital and its bots are counted exactly once. It SHALL return, for the selected range, per-session performance data, an automation summary, a recent-activity list, a universe-balance summary, and universe performers. This overview SHALL be provided in addition to the existing aggregated dashboard metrics, which remain unchanged. When no active sessions or assets exist, the overview SHALL return empty collections and zeroed aggregates rather than an error.

#### Scenario: Fetch the overview for a range

- **WHEN** a client requests the dashboard overview for a given range
- **THEN** the system SHALL return the per-session performance data, automation summary, recent activity, universe balance, and universe performers computed for that range over the active sessions

#### Scenario: Overview includes active bot sessions

- **WHEN** a client requests the dashboard overview and active strategy-bot sessions exist
- **THEN** the returned per-session performance data SHALL include the active bot sessions alongside the active AI paper-trading sessions, computed for the selected range

#### Scenario: Unsupported range value

- **WHEN** a client requests the overview with a range outside the supported set
- **THEN** the system SHALL reject the request rather than silently defaulting

#### Scenario: Empty system

- **WHEN** there are no active sessions and no assets
- **THEN** the system SHALL return empty collections and zeroed aggregates rather than an error

#### Scenario: Orchestrator bots are represented by their orchestrator

- **WHEN** a client requests the dashboard overview while an active orchestrator has deployed
  two active bots
- **THEN** the overview SHALL include one row for the orchestrator and SHALL NOT include
  separate rows for its two bots

### Requirement: Per-session performance data for the overview

For each active session the overview SHALL return the data needed to render aggregate performance, compare sessions, and compute per-session benchmark comparison lines over the selected range, without requiring the client to re-fetch when it changes which sessions are included. For each session this SHALL include a stable identifier, a display label, a `kind` discriminator identifying the session as an AI paper-trading session, a strategy bot, or a bot orchestrator, the allocated capital, the current value, the profit/loss and fees attributable to the selected range, the realised and unrealised profit/loss attributable to the selected range, a value series over the range suitable for plotting, the session's capital contributions — the session's opening capital effective at its start date plus any later capital-increase events, each a contribution amount and the date it became effective — and a since-inception benchmark buy-and-hold current value. The value series SHALL be windowed to the selected range; a session that has no value before the range start SHALL be represented as contributing zero until its first recorded value. AI sessions, strategy-bot sessions and bot orchestrators SHALL be returned in this same shape, distinguished only by the `kind` discriminator.

Each session's reported **current value** (and the unrealised profit/loss reported alongside it) SHALL be the session's live, most-recent value on a per-kind basis, so that both kinds are live on the same basis: for an **AI paper-trading** session it SHALL be the session's open positions marked to market against current quotes; for a **strategy-bot** session it SHALL be the session's most recently captured value observation — the latest intraday value point when it is more recent than the latest daily snapshot, otherwise the latest daily snapshot, otherwise cash plus open positions valued at cost when the session has neither (with a zero unrealised baseline in that cost-marked case). A bot session's reported current value SHALL therefore match the live current value already exposed by the per-bot current-value read rather than being pinned to its latest daily snapshot. No live broker or quote call SHALL be made to value a bot session. For a **bot orchestrator** the current value SHALL be its free capital plus the current value of each of its bots whose capital has not yet been returned — the same figure as the orchestrator's own value read — and its unrealised profit/loss SHALL be the sum of its active bots' unrealised profit/loss; no live broker or quote call SHALL be made to value it.

An orchestrator row SHALL use the orchestrator's **capital pool** as its allocated capital and as its **single opening contribution**, effective at its first daily snapshot date (or the current date before any snapshot); capital it recycles between its bots SHALL NOT be reported as new contributions. Its value series SHALL come from the orchestrator's daily snapshots, windowed to the range, with a single current-value point before the first snapshot exists; its range profit/loss SHALL be measured against its latest snapshot on or before the range start, or against the capital pool when there is none; its realised profit/loss and fees attributable to the range SHALL be the sums over all of its bots; and its since-inception benchmark buy-and-hold value SHALL value the capital pool in the orchestrator's benchmark on the same basis as AI sessions.

The session's **range realised profit/loss** SHALL be the sum of the realised profit/loss of the closed positions whose close falls within the selected range; for the maximum range this SHALL equal the session's cumulative realised profit/loss. The session's **range unrealised profit/loss** SHALL be the session's current live unrealised profit/loss on its open positions (valued at current market quotes) minus the unrealised profit/loss recorded in the session's daily value snapshot at the start of the range; when the session has no value snapshot at or before the range start — including the maximum range — the range-start unrealised baseline SHALL be zero, so the figure equals the current live unrealised profit/loss. The realised figure SHALL be gross of fees, and the realised and unrealised figures SHALL be returned as two independent amounts rather than as an additive decomposition of the range profit/loss.

The session's **since-inception benchmark value** SHALL be the current USD value of a contribution-aware buy-and-hold of the session's capital contributions in the session's own benchmark, computed on the same basis as the dashboard's combined-equity benchmark overlay: each contribution is treated as invested in the benchmark index at the index's close on the contribution's effective date and held thereafter, and the resulting position is valued at the index's latest available close. This money-weighted basis matches the money-weighted total-return figure the client derives, so the two are comparable. This figure is point-in-time and range-independent (the full benchmark history is used, not a range-windowed slice). When the session's benchmark has no priceable close for its contributions, the since-inception benchmark value SHALL be returned as null so the client can treat the comparison as unavailable rather than reporting a misleading excess.

#### Scenario: Session series windowed to the range

- **WHEN** the overview is requested for a range
- **THEN** each active session's returned value series SHALL cover the selected range and the session SHALL contribute zero for dates before its first recorded value

#### Scenario: Each row carries a kind discriminator

- **WHEN** the overview is requested
- **THEN** each returned session row SHALL carry a `kind` discriminator identifying it as an AI paper-trading session or a strategy bot, and bot rows SHALL be returned in the same shape as AI rows

#### Scenario: Range-relative profit/loss and fees

- **WHEN** the overview is requested for a range
- **THEN** each session's returned profit/loss SHALL be its value at the end of the range minus its value at the start of the range, and its fees SHALL be those incurred within the range

#### Scenario: Range-relative realised and unrealised profit/loss

- **WHEN** the overview is requested for a range
- **THEN** each session's returned realised profit/loss SHALL be the sum of its closed positions' realised profit/loss for lots closed within the range, and its returned unrealised profit/loss SHALL be its current live unrealised profit/loss minus the unrealised profit/loss recorded in its range-start value snapshot (or minus zero when it has no snapshot at the range start)

#### Scenario: Maximum range reduces realised and unrealised to cumulative

- **WHEN** the overview is requested for the maximum range
- **THEN** each session's returned realised profit/loss SHALL equal its cumulative closed-lot realised profit/loss and its returned unrealised profit/loss SHALL equal its current live unrealised profit/loss on open positions

#### Scenario: Bot current value reflects the freshest observation

- **WHEN** the overview is requested and an active strategy-bot session has a latest intraday value point more recent than its latest daily snapshot
- **THEN** that bot row's returned current value and unrealised profit/loss SHALL be taken from that intraday value point rather than from the latest daily snapshot, so the bot row is live on the same basis as AI rows; and when the bot has only daily snapshots its current value SHALL be the latest snapshot, and when it has neither it SHALL be cash plus open positions valued at cost with a zero unrealised baseline

#### Scenario: Session capital contributions included

- **WHEN** the overview is requested
- **THEN** each session's returned data SHALL include its capital contributions — its opening capital with the date it became effective and any later capital-increase amounts each with their effective date — so a client can compute a buy-and-hold benchmark comparison for that session

#### Scenario: Since-inception benchmark value included

- **WHEN** the overview is requested and a session's benchmark has priceable closes for its contributions
- **THEN** the session's returned data SHALL include a since-inception benchmark buy-and-hold current value equal to the current USD value of its contributions invested in its own benchmark on each contribution's effective date and held, so a client can aggregate an excess-return comparison across the selected sessions

#### Scenario: Since-inception benchmark value unavailable

- **WHEN** the overview is requested and a session's benchmark has no priceable close for its contributions
- **THEN** the session's since-inception benchmark value SHALL be returned as null

#### Scenario: Orchestrator row in the shared shape

- **WHEN** the overview is requested with an active orchestrator whose capital pool is $10,000,
  with $6,700 free and one bot currently worth $3,350
- **THEN** the orchestrator row SHALL carry the `kind` orchestrator, an allocated capital and
  single opening contribution of $10,000, and a current value of $10,050

#### Scenario: Recycled capital is not a new contribution

- **WHEN** an orchestrator stops a bot and deploys another one with the returned capital
- **THEN** the orchestrator row's contributions SHALL still be its single opening
  contribution of the capital pool

### Requirement: Money-weighted aggregate performance

The overview SHALL define aggregate performance across a set of sessions as money-weighted rather than a simple average of per-session percentages. The aggregate return over a range SHALL be the sum of the sessions' range profit/loss divided by the sum of the sessions' value at the range start; for the maximum range it SHALL be measured against the sum of allocated capital. The aggregate profit/loss SHALL be the sum of the sessions' range profit/loss, and the aggregate value SHALL be the sum of the sessions' current values.

#### Scenario: Aggregate return is money-weighted

- **WHEN** aggregate performance is computed over multiple sessions of differing size
- **THEN** the aggregate return SHALL be the summed range profit/loss divided by the summed starting value (or summed allocated capital for the maximum range), not the mean of the sessions' individual return percentages

### Requirement: Automation summary in the overview

The overview SHALL include an automation summary describing the health of the AI run automation: the most recent rebalance run with its status and time, whether a run is currently in flight, the count of failed runs within the selected range, and the approximate next scheduled run derived from the fixed daily rebalance cron times. The next-run approximation SHALL be presented as approximate and MAY ignore market holidays. The summary SHALL also list the **failing sessions** — active sessions whose most recent rebalance run failed — each with its id, display name, model, whether that model is retired, the run's error and its time; and the **sessions on retired models** — active sessions whose model is retired — each with its id, display name and model. Both lists SHALL be independent of the dashboard range.

#### Scenario: Automation health reported

- **WHEN** the overview is requested
- **THEN** it SHALL report the latest rebalance run's status and time, whether a run is in flight, the failed-run count within the range, and an approximate next run time

#### Scenario: Failing session listed with its error

- **WHEN** an active session's latest rebalance run failed because its model was rejected by the provider
- **THEN** the summary SHALL list that session with its model and the run's error

#### Scenario: Recovered session not listed

- **WHEN** an active session's earlier run failed but its most recent rebalance run succeeded
- **THEN** the summary SHALL NOT list it as failing

#### Scenario: Retired-model sessions listed

- **WHEN** two active sessions use a retired model
- **THEN** the summary SHALL list both with their model, and SHALL NOT list sessions on non-retired models

### Requirement: Recent activity in the overview

The overview SHALL include a list of recent AI runs across sessions within the selected range — covering build, rebalance, and close events — ordered newest first and limited to a capped number of entries. Each entry SHALL identify its session, its kind, its status, and its time.

#### Scenario: Recent activity within the range

- **WHEN** the overview is requested for a range
- **THEN** it SHALL return the most recent AI runs within that range, newest first, capped at a maximum count, each identifying its session, kind, status, and time

### Requirement: Universe balance and performers in the overview

The overview SHALL include universe-balance summaries and universe performers. Each balance summary SHALL describe the current composition of one universe independent of the selected range: the eligible versus ineligible split and, for a stock universe, the number of sectors represented and the largest sector's share. The performers SHALL list the best and worst tracked assets by market return over the selected range, each limited to a small fixed count, using per-asset market returns derived from stored price history; assets without enough history to produce a return for the range SHALL be excluded from the ranking.

#### Scenario: Balance summary is range-independent

- **WHEN** the overview is requested for any range
- **THEN** each universe-balance summary SHALL reflect the current composition (eligible/ineligible split, and for a stock universe sectors represented and largest sector share) regardless of the selected range

#### Scenario: Best and worst performers over the range

- **WHEN** the overview is requested for a range
- **THEN** it SHALL return the best and worst tracked assets by market return over that range, each capped at a small fixed count, excluding assets that lack enough stored history to produce a return for the range

### Requirement: Benchmark price series in the overview

The range-scoped overview SHALL include, for each benchmark index in the fixed benchmark catalog, a price series over the selected range that a client uses to build a benchmark comparison line for the combined equity curve. Each series SHALL identify its benchmark by a stable identifier and a display name, and SHALL contain a sequence of points, each a date and that index's closing price on that date. The series SHALL be windowed to the plotted era on the same date basis as the per-session value series, except that its window SHALL extend back far enough to price the **earliest contribution across the active sessions**: the series SHALL include a closing price on or before the earliest session contribution's effective date, even when that date precedes the selected range window, so that **no** selected session's contribution is left unpriceable and dropped from the benchmark line. (A session's contributions comprise its opening capital at its first value-snapshot date plus any later capital increases, and are not windowed to the range.) The price series SHALL carry index prices only; it SHALL NOT be pre-converted to any portfolio-relative dollar value, because the dollar comparison line depends on which sessions the client has selected and on each session's capital contributions — the client combines the index prices with the selected sessions' contributions to produce a buy-and-hold dollar line that invests each session's contributed capital in that index at each contribution's effective date and holds. A benchmark whose stored prices do not cover the range SHALL be represented as present in the catalog list but with an empty series rather than being omitted or causing an error.

#### Scenario: Benchmark series returned for the range

- **WHEN** a client requests the dashboard overview for a given range
- **THEN** the overview SHALL include, for each catalog benchmark, that index's identifier, display name, and a date/price series covering the plotted era

#### Scenario: Session opened before the range start is still priceable

- **WHEN** a client requests the overview for a range whose start falls after some active session's opening date, so that session's opening contribution precedes the earliest range-windowed value point
- **THEN** each catalog benchmark's price series SHALL include a closing price on or before that session's earliest contribution date, so the client can price that contribution and count the session's capital in the benchmark line rather than dropping it

#### Scenario: Benchmark with no prices over the range

- **WHEN** a catalog benchmark has no stored prices within the plotted era
- **THEN** the overview SHALL still list that benchmark but with an empty price series, rather than omitting it or returning an error

#### Scenario: Empty system

- **WHEN** there are no active sessions and no assets
- **THEN** the overview SHALL return the benchmark catalog entries with empty price series rather than an error

### Requirement: Market state in the overview

The dashboard overview SHALL report whether the US equity market is currently open as a boolean, derived from the broker market clock. The derivation SHALL be fault-tolerant: if the market-clock lookup fails or is unavailable for any reason, the overview SHALL fall back to a documented default (reported as open, matching the valuation layer's existing default-open convention) rather than failing, so the overview endpoint always succeeds. Reporting the market state SHALL NOT change how any session's value is computed: equities remain marked to their last official close when the market is closed, crypto remains priced live, strategy bots remain valued from their last stored observation, and the refetch cadence is unchanged. The dashboard SHALL display a corresponding market open/closed status label derived from this field.

#### Scenario: Market is open

- **WHEN** a client requests the dashboard overview while the equity market clock reports open
- **THEN** the overview SHALL report the market state as open
- **AND** the dashboard SHALL display a status label indicating the market is open

#### Scenario: Market is closed

- **WHEN** a client requests the dashboard overview while the equity market clock reports closed
- **THEN** the overview SHALL report the market state as closed
- **AND** the dashboard SHALL display a status label indicating the market is closed

#### Scenario: Market clock unavailable

- **WHEN** a client requests the dashboard overview and the market-clock lookup fails or is unavailable
- **THEN** the overview SHALL still be returned successfully with the documented default market state rather than returning an error
- **AND** the dashboard SHALL display a status label reflecting that default state

#### Scenario: Valuation behaviour is unaffected

- **WHEN** the overview reports the market as closed
- **THEN** each session's reported current value SHALL be computed exactly as it was before this field existed, with equities marked to their last official close, crypto priced live, and strategy bots valued from their last stored observation

### Requirement: Per-portfolio AI cost breakdown

The dashboard SHALL expose an endpoint that returns the **all-time cumulative** AI (LLM)
cost **per paper-trading portfolio** and **per bot orchestrator**, together with a grand
total across both.

The breakdown SHALL cover all **active** paper-trading sessions and all **active** bot
orchestrators (stopped and archived ones are excluded) and SHALL be **independent of** the
dashboard range selector — the figures are cumulative since each began, not scoped to any
range.

Each portfolio row SHALL carry the session identifier, the portfolio display label, and
the session's cumulative AI cost. Cost SHALL be sourced from the same LiteLLM `SpendLogs`
data as the per-session AI cost tile (summing `spend` by the `cadence_session_id`
metadata key), aggregated in a **single batched query** rather than one query per session.
Each orchestrator row SHALL carry the orchestrator identifier, its label, and its
all-time AI cost, computed as the sum of its decision runs' spend (by each run's trace
identifier), likewise read in a single batched query. The grand total SHALL be the sum of
every readable portfolio and orchestrator cost.

When the cost source is unconfigured or unavailable, cost SHALL degrade to a null value
(never a fabricated `0` and never an error): the endpoint SHALL still return the portfolio
and orchestrator rows with a null cost, and the total SHALL be null when no row has a
readable cost. A session or orchestrator that simply has no recorded spend SHALL read as
`0`, distinct from the unavailable (null) state.

#### Scenario: Breakdown lists every active portfolio's all-time cost with a total

- **WHEN** a client requests the AI cost breakdown and the cost source is reachable
- **THEN** the response includes one row per active paper-trading session with its
  portfolio label and cumulative AI cost
- **AND** a grand total equal to the sum of the per-portfolio and per-orchestrator costs

#### Scenario: Stopped and archived sessions are excluded

- **WHEN** a session is stopped or archived
- **THEN** it does not appear in the breakdown rows and its cost is not in the total

#### Scenario: Cost is aggregated in a single query, not per session

- **WHEN** the breakdown is computed for N sessions
- **THEN** the cumulative costs are read with a single grouped query over `SpendLogs`
  keyed by `cadence_session_id`, not one query per session

#### Scenario: A session with no recorded spend reads as zero

- **WHEN** a session has no matching `SpendLogs` rows but the cost source is reachable
- **THEN** that portfolio's cost is `0`, distinct from the unavailable state

#### Scenario: Cost source unavailable degrades to null without error

- **WHEN** the LiteLLM cost source is unconfigured or a query against it fails
- **THEN** the endpoint still returns the portfolio and orchestrator rows with a null cost
  and a null total
- **AND** the request does not fail

#### Scenario: Breakdown ignores the dashboard range

- **WHEN** a client requests the AI cost breakdown
- **THEN** the returned costs are all-time cumulative and do not change with any dashboard
  range selection

#### Scenario: Active orchestrators are listed and counted in the total

- **WHEN** a client requests the AI cost breakdown while an active orchestrator's runs
  have recorded spend
- **THEN** the response includes a row for that orchestrator with its label and all-time
  AI cost, and the grand total includes it

#### Scenario: Stopped and archived orchestrators are excluded

- **WHEN** an orchestrator is stopped or archived
- **THEN** it does not appear in the breakdown rows and its cost is not in the total

### Requirement: Tick health in the overview

The overview SHALL include a tick-health summary for the strategy-bot tick: the time and counts
(processed, skipped, failed, reconciled, market open) of the most recent recorded tick and whether
it failed with its error; whether ticks are **stale** — the equity market is open and no tick has
been recorded for more than 15 minutes (or none at all); and the list of bots with a recorded
failure, each with its id, display name, consecutive failure count, latest failure time and error
message. The summary SHALL be independent of the dashboard range.

#### Scenario: Healthy ticks

- **WHEN** the market is open, the latest tick ran 3 minutes ago and no bot is failing
- **THEN** the summary SHALL report that tick, not stale, and no failing bots

#### Scenario: Ticks have stopped

- **WHEN** the market is open and the latest recorded tick is 40 minutes old
- **THEN** the summary SHALL report ticks as stale

#### Scenario: Closed market is never stale

- **WHEN** the market is closed and the latest tick is hours old
- **THEN** the summary SHALL NOT report ticks as stale

#### Scenario: Failing bots are listed

- **WHEN** one bot has failed its last two ticks
- **THEN** the summary SHALL list that bot with two consecutive failures and its error

### Requirement: Overview degrades when the broker is unreachable

When the brokerage cannot be reached, the overview SHALL still respond within a bounded time instead of waiting on repeated brokerage timeouts. It SHALL value each session from its latest end-of-day snapshot (falling back to its cost basis when it has no snapshot) rather than live prices, and SHALL report `broker_reachable` as false so clients can label the figures as last-known. When the brokerage is reachable `broker_reachable` SHALL be true and valuation SHALL be unchanged.

#### Scenario: Outage degrades instead of hanging

- **WHEN** the overview is requested while the brokerage is unreachable
- **THEN** the system SHALL respond promptly with snapshot-based values and `broker_reachable` false

#### Scenario: Normal operation unchanged

- **WHEN** the brokerage is reachable
- **THEN** the overview SHALL report `broker_reachable` true with live valuation exactly as before

### Requirement: Recommender model health in the overview

For an administrator caller, the overview's automation/health data SHALL report whether the effective recommender model is retired, together with the model id, so the Health section can warn that platform AI features (recommendation runs without a chosen model, bot summaries) will fail until it is changed. Non-administrators SHALL receive no recommender-model information (the field SHALL be absent or null) and SHALL be unaffected by the condition.

#### Scenario: Retired recommender model reported to an admin

- **WHEN** an administrator loads the overview while the effective recommender model is retired
- **THEN** the health data SHALL include that model id flagged retired

#### Scenario: Healthy recommender model

- **WHEN** the effective recommender model is not retired
- **THEN** the health data SHALL report no recommender-model problem

#### Scenario: Non-admin sees nothing

- **WHEN** a non-administrator loads the overview
- **THEN** no recommender-model information SHALL be included

### Requirement: Retired-model orchestrators in the overview

The overview's retired-model list SHALL include non-archived bot orchestrators, within the caller's owner scope, whose model is retired, each identified by name and model and marked as an orchestrator, alongside the portfolios already listed, so one list drives the migration action for both kinds.

#### Scenario: Orchestrator on a retired model listed

- **WHEN** the caller has an active orchestrator on a retired model
- **THEN** the retired-model list SHALL include it, marked as an orchestrator, with its model

#### Scenario: Migrated orchestrator drops off

- **WHEN** that orchestrator has been migrated to a non-retired model
- **THEN** the next overview SHALL no longer list it

### Requirement: Holdings overlap between AI portfolios

The system SHALL provide a read-only endpoint returning how much the caller's active AI-managed paper-trading sessions (AI portfolios) overlap in their **current** holdings. It SHALL cover only the caller's own active AI portfolios — the same set the dashboard overview aggregates as AI sessions — and SHALL NOT include strategy bots or bot orchestrators. It SHALL NOT take a range parameter: it reflects current holdings only.

Each portfolio's holdings SHALL be its open ledger positions valued at market the same way the portfolio's own value is (live quotes, the last official close for equities while the market is closed, average cost when no price is available, and average cost when the brokerage is unreachable). A position's **weight** SHALL be its market value divided by the portfolio's total invested value (the sum of its positions' market values), so cash held by a portfolio does not reduce its overlap. Tickers SHALL be compared case-insensitively after the app's ticker normalisation.

The response SHALL contain:

- **Pairs**: one entry for every unordered pair of portfolios that both hold at least one position, carrying both portfolios' ids and labels, the **weight overlap** — the sum over the tickers both hold of the smaller of the two weights, a fraction in [0, 1] — the number of shared tickers, and the shared tickers sorted alphabetically. Pairs with no shared ticker SHALL be included with an overlap of 0. Pairs SHALL be ordered by overlap descending, then shared-ticker count descending, then by the two labels.
- **Common holdings**: the tickers held by at least two portfolios, each with the number of portfolios holding it and the combined market value across them, ordered by holder count descending, then combined market value descending, then ticker ascending, limited to the first 10.
- The number of portfolios considered and how many of them hold positions.

A portfolio with no open positions SHALL be counted but SHALL NOT appear in any pair or contribute to any common holding. When fewer than two portfolios hold positions, the pairs and common holdings SHALL be empty rather than an error.

#### Scenario: Identical portfolios overlap fully

- **WHEN** two active AI portfolios each hold exactly A and B at the same weights
- **THEN** their pair SHALL have an overlap of 1.0 and two shared tickers, A and B

#### Scenario: Disjoint portfolios

- **WHEN** one portfolio holds only A and B and another holds only C
- **THEN** their pair SHALL be present with an overlap of 0 and no shared tickers

#### Scenario: Partial overlap uses the smaller weight

- **WHEN** portfolio X holds A at 60% and B at 40% of its invested value, and portfolio Y holds A at 30% and C at 70%
- **THEN** the X–Y pair SHALL have an overlap of 0.3 and one shared ticker, A

#### Scenario: Cash does not dilute overlap

- **WHEN** two portfolios hold the same single ticker, one with half its value in cash and one fully invested
- **THEN** their pair SHALL have an overlap of 1.0

#### Scenario: Most commonly held names

- **WHEN** three portfolios hold A, two hold B, and only one holds C
- **THEN** the common holdings SHALL list A (3 portfolios) before B (2 portfolios), each with its combined market value, and SHALL NOT list C

#### Scenario: Ties ordered by combined value then ticker

- **WHEN** two tickers are each held by the same number of portfolios
- **THEN** the one with the larger combined market value SHALL be listed first, and equal values SHALL be ordered by ticker

#### Scenario: Fewer than two portfolios with positions

- **WHEN** the caller has one active AI portfolio with positions and another that is all cash
- **THEN** the response SHALL report two portfolios, one with positions, and empty pairs and common holdings

#### Scenario: Only the caller's AI portfolios

- **WHEN** the caller requests holdings overlap while another user's active AI portfolio and the caller's own strategy bots exist
- **THEN** the response SHALL consider only the caller's own active AI portfolios

#### Scenario: Brokerage unreachable

- **WHEN** the brokerage cannot be reached while holdings overlap is requested
- **THEN** the system SHALL value the positions at average cost and still return the overlap rather than an error

### Requirement: Rules-based portfolios on the dashboard

The overview SHALL return rules-based portfolios alongside AI portfolios, bots and orchestrators, with
a kind of their own, and the dashboard SHALL badge them as rules-based instead of AI. The AI cost
breakdown SHALL leave them out, because they use no AI. The holdings overlap SHALL cover the user's
rules-based portfolios together with the AI portfolios.

#### Scenario: Leaderboard

- **WHEN** a user has an AI portfolio and a rules-based portfolio and opens the dashboard
- **THEN** both SHALL be listed, the first badged as AI and the second as rules

#### Scenario: AI cost breakdown

- **WHEN** a client requests the AI cost breakdown while a rules-based portfolio is active
- **THEN** the breakdown SHALL contain no row for it

#### Scenario: Shared holding

- **WHEN** an AI portfolio and a rules-based portfolio of the same user hold the same stock
- **THEN** the holdings overlap SHALL report the pair

### Requirement: Balance summary per universe

The overview SHALL contain one balance summary for each universe that has an asset, with the name of the
universe, in the order S&P 500, S&P MidCap 400, Crypto. Each summary SHALL count only the assets of its
universe. The summary of Crypto SHALL contain no sector figures. The performers
SHALL be chosen from the assets of all universes, each once.

#### Scenario: Two universes

- **WHEN** both stock universes have stocks and the Crypto universe is empty
- **THEN** the overview SHALL contain two named balance summaries and one list of best and worst performers

#### Scenario: Second universe is empty

- **WHEN** the S&P MidCap 400 and the Crypto universe are empty
- **THEN** the overview SHALL contain only the balance summary of the S&P 500 universe

#### Scenario: Crypto

- **WHEN** the S&P 500 universe has 156 stocks and the Crypto universe has 4 assets
- **THEN** the overview SHALL contain a summary with 156 stocks and one for Crypto with 4 assets and their eligibility split

### Requirement: Composition metrics of one universe

The dashboard metrics SHALL accept any of the three universes and then SHALL count only its assets. Without a universe they SHALL cover all universes and count each asset once.

#### Scenario: Metrics of the second universe

- **WHEN** a client requests the metrics for the S&P MidCap 400
- **THEN** the size, the eligibility split and the breakdowns SHALL describe only that universe

#### Scenario: Metrics of a stock universe

- **WHEN** a client requests the metrics for the S&P 500 while the Crypto universe has assets
- **THEN** no crypto asset SHALL be counted
