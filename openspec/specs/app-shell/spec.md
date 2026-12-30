# app-shell Specification

## Purpose
Provides the web application's persistent shell and navigation so users can move between the dashboard, assets, portfolios, and paper-trading views, and interact with asynchronous AI runs through a consistent, responsive interface.

## Requirements

### Requirement: Persistent application shell

The system SHALL present a persistent shell (header and sidebar navigation with the main content area) around every page. Navigation SHALL offer entries for Dashboard, Assets, Watchlist, Portfolios, Runs, and System, and SHALL indicate the active view. There SHALL be a single "Portfolios" entry for the unified portfolios-and-paper-trading area; there SHALL NOT be a separate "Paper Trading" entry. The shell SHALL be responsive, collapsing the sidebar on small viewports.

#### Scenario: Navigate between views

- **WHEN** a user selects a navigation entry
- **THEN** the application SHALL render that view within the shell and mark the entry active without a full page reload

#### Scenario: Single Portfolios navigation entry

- **WHEN** a user views the sidebar navigation
- **THEN** the navigation SHALL show one "Portfolios" entry for the merged area and SHALL NOT show a separate "Paper Trading" entry

#### Scenario: Small viewport

- **WHEN** the viewport is narrow
- **THEN** the sidebar SHALL collapse into a toggleable menu

### Requirement: Asset management views

The system SHALL provide a view to add an asset, browse the paginated/searchable/filterable asset list, and open an asset's detail (including its recent price history and profile). Errors from the API (duplicate, unknown ticker, data unavailable) SHALL be surfaced to the user with a meaningful message. In the asset list, each asset that is not tradable on Alpaca — a foreign or otherwise unpriceable listing, identified by the absence of a resolved Alpaca symbol — SHALL be visually flagged as not tradable, distinct from the asset's eligibility status; assets that are tradable on Alpaca SHALL NOT carry that flag.

#### Scenario: Add and browse assets

- **WHEN** a user adds a ticker and browses the list
- **THEN** the newly added asset SHALL appear in the list and be openable in a detail view

#### Scenario: Add error surfaced

- **WHEN** adding a ticker returns a duplicate/unknown/unavailable error
- **THEN** the UI SHALL display a corresponding message and remain usable

#### Scenario: Not-tradable asset is flagged in the list

- **WHEN** a user browses the asset list and an asset has no resolved Alpaca symbol (a foreign or unpriceable listing)
- **THEN** the UI SHALL show a not-tradable indicator on that asset's row, separate from its eligibility status, that explains the asset cannot be traded on Alpaca and should be replaced with a tradable US listing

#### Scenario: Tradable asset is not flagged

- **WHEN** a user browses the asset list and an asset has a resolved Alpaca symbol
- **THEN** the UI SHALL NOT show the not-tradable indicator on that asset's row

### Requirement: AI run views with polling

The system SHALL let a user start asynchronous AI runs (recommendations, portfolio build, rebalance) and SHALL poll their status until a terminal state, reflecting progress and final outcome in the UI without manual refresh.

#### Scenario: Start and follow a run

- **WHEN** a user starts an AI recommendation, build, or rebalance
- **THEN** the UI SHALL show it as in-progress and SHALL automatically update to the final result when the run reaches a terminal state

### Requirement: Watchlist table view

The system SHALL provide a Watchlist view that lets the user trigger an AI-driven watchlist recommendation
run and browse the resulting watchlist entries. Triggering a run SHALL reuse the asynchronous AI-run
polling behavior (showing the run as in-progress and updating to its terminal outcome without a manual
refresh). The view SHALL present the watchlist assets (kept separate from the Assets view) as a
**searchable, sortable, and filterable table** mirroring the Assets list: a text search over ticker/name,
sortable ticker and name columns, and category/sector filters. Each row SHALL link to that asset's detail
view, where the asset's fundamentals and technical indicators are shown. The watchlist view SHALL NOT
render each entry's fundamentals or technical-indicator values inline in the list (those are surfaced on
the asset detail view). Errors from the API SHALL be surfaced with a meaningful message.

#### Scenario: Trigger a watchlist recommendation

- **WHEN** a user starts an AI watchlist recommendation from the Watchlist view
- **THEN** the UI SHALL show the run as in-progress and SHALL automatically
  update to its final outcome when the run reaches a terminal state

#### Scenario: Browse the watchlist as a table

- **WHEN** a user opens the Watchlist view with watchlist assets present
- **THEN** the UI SHALL list those entries in a table that can be searched by
  ticker/name, sorted by ticker and name, and filtered by category and sector

#### Scenario: Jump from a watchlist row to the asset detail

- **WHEN** a user selects a watchlist entry's row
- **THEN** the UI SHALL open that asset's detail view, where its fundamentals
  and technical indicators are shown

#### Scenario: Watchlist is separate from the universe

- **WHEN** a user views the Assets (universe) list and the Watchlist view
- **THEN** an asset that is only on the watchlist SHALL appear only in the Watchlist view, and a stock that
  is also in a universe SHALL appear in both and be marked with that universe in the Watchlist view

### Requirement: Asset detail fundamentals and technical indicators

The asset detail view SHALL display, for the opened asset, its available SEC
EDGAR fundamentals (for example revenue, margins, cash flow, earnings, and
company details), indicating when the asset's fundamentals are unavailable. The
asset detail view SHALL also display the asset's **short-window
technical-indicator profile** (the momentum/mean-reversion subset — for example
RSI, MACD, EMA, Bollinger, historical volatility, and volume signals), and SHALL
show an explicit **insufficient-history** state when the asset's price history is
below the technical minimum-history floor rather than rendering mostly-empty
indicator values. These sections SHALL render for any asset (universe or
watchlist) through the same detail view. The asset detail view SHALL NOT present
a long-window uptrend trend-gate verdict as a buy/sell signal. Errors loading the
fundamentals or technical data SHALL be surfaced with a meaningful message and
SHALL NOT prevent the rest of the detail view from rendering.

#### Scenario: Detail shows fundamentals when available

- **WHEN** a user opens the detail view for an asset that has fundamentals
- **THEN** the UI SHALL display that asset's available fundamentals

#### Scenario: Detail indicates unavailable fundamentals

- **WHEN** a user opens the detail view for an asset whose fundamentals could not be fetched or do not exist
- **THEN** the UI SHALL indicate that the asset's fundamentals are unavailable rather than showing empty values

#### Scenario: Detail shows the short-window technical profile

- **WHEN** a user opens the detail view for an asset whose history is at or above the technical minimum-history floor and whose indicator snapshot exists
- **THEN** the UI SHALL display that asset's short-window technical-indicator profile

#### Scenario: Detail shows an insufficient-history state

- **WHEN** a user opens the detail view for an asset whose history is below the technical minimum-history floor
- **THEN** the UI SHALL show an explicit insufficient-history state for the technical indicators rather than mostly-empty values

### Requirement: Portfolio and paper-trading views

The system SHALL provide a single unified **Portfolios** area — one list view and one per-session detail view — replacing the previously separate portfolio and paper-trading views. The unified list SHALL be session-driven: each row is a paper-trading session, and the list SHALL present, alongside each session's status, allocated capital, trade count, current portfolio value, realised profit/loss, unrealised profit/loss, and **portfolio age** (how long the session has been running, derived from the session's creation time and rendered as a compact human-readable duration, with the exact creation date available on hover), the portfolio-definition attributes of the session's portfolio — its risk profile and its number of holdings. The list's per-row current portfolio value, realised profit/loss, and unrealised profit/loss SHALL be marked to market from live quotes on an all-time basis, using the same definition of the three figures as the session detail view's performance KPIs (current value is the net asset value net of fees, realised profit/loss is the cumulative closed-lot realised profit/loss, and unrealised profit/loss is the current mark-to-market gain or loss on open positions). The list SHALL show the AI portfolio build form and the multi-session performance-comparison chart above the table. Opening a row SHALL navigate to the session's detail view at `/portfolios/:id`, where the identifier is the session's id. The session list and the session detail header SHALL identify each session by its portfolio name as the primary label, and SHALL present the strategy as secondary context rather than the primary identifier. When a session has no resolvable portfolio name, the UI SHALL fall back to the strategy label. The session detail view SHALL display its trades, runs, positions, and AI-portfolio events. The session detail view SHALL additionally display the session's **portfolio definition**, resolved via the session's portfolio reference: an overview of the portfolio's source, risk profile, maximum allocation, number of holdings, creation time, and source run, together with a holdings list whose tickers each link to the asset's detail view; when the session has no resolvable portfolio, the detail view SHALL still render the session content and SHALL omit the portfolio-definition section rather than erroring. The session detail view SHALL display the session's **AI model** — the model its AI runs execute on, shown by its catalog display name. The session detail view SHALL display the session's **automatic stop-loss configuration** — whether it is enabled and, when enabled, its threshold percentage. The session detail view SHALL display the session's **risk-guardrail configuration** — whether the guardrails are enabled and, when enabled, the maximum percentage per asset, the maximum percentage per asset class, the minimum number of positions, and the maximum invested percentage. The session detail view SHALL display the session's **learning-feedback configuration** — whether learning feedback (informing the rebalance agent of the session's recent prior-run outcomes) is enabled and, when enabled, its learning window (number of recent days). The session detail view SHALL display the session's **company-fundamentals configuration** — whether company fundamentals (supplying the rebalance agent with per-ticker company financials) are enabled. The session detail view SHALL display the session's **price-ML configuration** — whether the price-ML signal (supplying the rebalance agent with a per-ticker learned price-direction estimate) is enabled. The session detail view SHALL display the session's **news-sentiment configuration** — whether news sentiment (supplying the rebalance agent with per-ticker recent-news tone) is enabled. The session detail view SHALL display the session's **watchlist-inclusion configuration** — whether the candidate universe the AI picks from includes the user's watchlist-membership assets. The session detail view SHALL display the session's **technical-indicator configuration** — whether the technical-indicator trend strategy (restricting entries to assets in a confirmed uptrend and attaching trend context to holdings on the build and every rebalance) is enabled. Among the session's trades and runs, those produced by the automatic stop-loss SHALL be identifiable as stop-loss activity (rather than AI-driven build or rebalance activity). On the session detail view, a run that was produced by an AI build or rebalance SHALL link to that run's detail view; a run not backed by an AI-portfolio event SHALL remain non-interactive. The legacy `/paper-trading` and `/paper-trading/:id` paths SHALL redirect to `/portfolios` and `/portfolios/:id` respectively, preserving the identifier, so existing links continue to work.

On the session detail view, each of the four tables — AI-portfolio events, trades, closed positions, and runs — SHALL show one fixed-size page of rows at a time rather than a single unbounded list, with the first page showing the most recent rows. The default page size SHALL be 5 rows for the AI-portfolio events and runs tables and 10 rows for the trades and closed-positions tables. Each table SHALL provide page-through navigation (moving to the previous and next page, without infinite scroll) and SHALL indicate the user's position within the whole (for example, the current page relative to the total number of pages or rows). When a table has no more than one page of rows, its navigation SHALL convey that there are no further pages. Paging one table SHALL NOT change the page shown by the other tables.

#### Scenario: Inspect a paper-trading session

- **WHEN** a user opens a paper-trading session
- **THEN** the UI SHALL display its trades, runs, positions, and the AI decision events for that session

#### Scenario: Single unified Portfolios list

- **WHEN** a user opens the Portfolios area
- **THEN** the UI SHALL show one session-driven list of the user's portfolios (one row per paper-trading session) rather than separate portfolio and paper-trading lists

#### Scenario: List shows portfolio definition alongside performance

- **WHEN** a user views the unified Portfolios list
- **THEN** each row SHALL show the session's status, allocated capital, trade count, current portfolio value, realised profit/loss, and unrealised profit/loss together with the portfolio's risk profile and its number of holdings

#### Scenario: List shows portfolio age

- **WHEN** a user views the unified Portfolios list
- **THEN** each row SHALL show the session's portfolio age — a compact human-readable duration since the session was created (for example `5d`, `3w`, `2mo`, or `1y`) — with the session's exact creation date available on hover

#### Scenario: List shows live marked-to-market value and P&L

- **WHEN** a user views the unified Portfolios list for a session holding open positions
- **THEN** that row's current value, realised profit/loss, and unrealised profit/loss SHALL be marked to market from live quotes (not a stale stored valuation), consistent with the figures the session's detail view shows

#### Scenario: List shows the build form and comparison chart

- **WHEN** a user opens the unified Portfolios list
- **THEN** the UI SHALL present the AI portfolio build form and the multi-session performance-comparison chart above the list table

#### Scenario: Detail folds in the portfolio definition

- **WHEN** a user opens a session's detail view and the session has a resolvable portfolio
- **THEN** the UI SHALL display the portfolio's overview (source, risk profile, maximum allocation, number of holdings, creation time, and source run) and a holdings list whose tickers each link to the asset's detail view

#### Scenario: Detail for a session with no resolvable portfolio

- **WHEN** a user opens a session's detail view and the session has no resolvable portfolio
- **THEN** the UI SHALL still render the session content and SHALL omit the portfolio-definition section rather than showing an error

#### Scenario: Legacy paper-trading routes redirect

- **WHEN** a user navigates to `/paper-trading` or `/paper-trading/:id`
- **THEN** the UI SHALL redirect to `/portfolios` or `/portfolios/:id` respectively, preserving the identifier

#### Scenario: Sessions are labeled by portfolio

- **WHEN** a user views the unified Portfolios list or a session's detail header
- **THEN** the UI SHALL show the portfolio name as the primary label and the strategy as secondary context

#### Scenario: Fallback when portfolio name is missing

- **WHEN** a session has no resolvable portfolio name
- **THEN** the UI SHALL show the strategy label in place of the portfolio name

#### Scenario: Session shows its model

- **WHEN** a user opens a session's detail view
- **THEN** the UI SHALL display the AI model the session runs on, by its catalog display name

#### Scenario: Session shows its stop-loss configuration

- **WHEN** a user opens a session's detail view
- **THEN** the UI SHALL display whether the automatic stop-loss is enabled and, when enabled, its threshold percentage

#### Scenario: Session shows its guardrail configuration

- **WHEN** a user opens a session's detail view for a session built with the risk guardrails enabled
- **THEN** the UI SHALL display that the guardrails are enabled together with the maximum percentage per asset, the maximum percentage per asset class, the minimum number of positions, and the maximum invested percentage

#### Scenario: Session shows guardrails disabled

- **WHEN** a user opens a session's detail view for a session built without the risk guardrails
- **THEN** the UI SHALL indicate that the risk guardrails are disabled

#### Scenario: Session shows its learning-feedback configuration

- **WHEN** a user opens a session's detail view
- **THEN** the UI SHALL indicate whether learning feedback is enabled for that session and, when enabled, its learning window

#### Scenario: Session shows its fundamentals configuration

- **WHEN** a user opens a session's detail view
- **THEN** the UI SHALL indicate whether company fundamentals are enabled for that session

#### Scenario: Session shows its price-ML configuration

- **WHEN** a user opens a session's detail view
- **THEN** the UI SHALL indicate whether the price-ML signal is enabled for that session

#### Scenario: Session shows its news-sentiment configuration

- **WHEN** a user opens a session's detail view
- **THEN** the UI SHALL indicate whether news sentiment is enabled for that session

#### Scenario: Session shows its watchlist-inclusion configuration

- **WHEN** a user opens a session's detail view
- **THEN** the UI SHALL indicate whether the session's candidate universe includes watchlist-membership assets

#### Scenario: Session shows its technical-indicator configuration

- **WHEN** a user opens a session's detail view
- **THEN** the UI SHALL indicate whether the technical-indicator trend strategy is enabled for that session

#### Scenario: Stop-loss activity is identifiable

- **WHEN** a user views the trades and runs of a session that has been stopped out at least once
- **THEN** the UI SHALL identify the stop-loss sale trades and stop-loss runs as stop-loss activity, distinct from AI build or rebalance activity

#### Scenario: AI-driven run links to its detail view

- **WHEN** a user views the runs table of a session and a run was produced by an AI build or rebalance
- **THEN** the UI SHALL present that run row as a link that opens the run's detail view

#### Scenario: Non-AI run is not linked

- **WHEN** a user views the runs table of a session and a run was not produced by an AI build or rebalance (for example an automatic stop-loss run)
- **THEN** the UI SHALL present that run row as non-interactive text with no link

#### Scenario: Tables show one page at a time

- **WHEN** a user opens a session whose events, trades, closed positions, or runs exceed the table's default page size
- **THEN** the UI SHALL show only the first page of the most recent rows for that table — 5 rows for events and runs, 10 rows for trades and closed positions — with page-through controls to reach the remaining rows

#### Scenario: Browsing pages of a table

- **WHEN** a user advances to the next or previous page of one of the four tables
- **THEN** the UI SHALL load and display that page's rows for that table and update the indicator of the user's position within the total, while leaving the other tables on their current page

#### Scenario: Single-page table

- **WHEN** a table has no more than one page of rows
- **THEN** the UI SHALL indicate there are no further pages to browse

### Requirement: AI run history and detail views

The system SHALL provide a Runs view that lists AI runs (build and rebalance) across all sessions, newest first, showing at least each run's type, status, number of orders executed, and time, and SHALL let a user open a run to a detail view. The run detail view SHALL show the run's AI reasoning, the AI model that produced the run (by its catalog display name), its research (each web search's query and results), the trades the run opened, the positions the run closed, and — when the run recorded trend-decision context — the technical-indicator picture behind the run: the candidates that were filtered out by the trend gate (each with the reason it failed) and the indicator annotations that were handed to the AI for the surviving candidates and for the current holdings (including the holdings' reversal flags). When a run recorded no trend-decision context, the detail view SHALL simply omit that section rather than show an error.

#### Scenario: Browse runs

- **WHEN** a user opens the Runs view
- **THEN** the UI SHALL list AI runs across all sessions newest first and allow opening any run's detail

#### Scenario: Inspect a run

- **WHEN** a user opens a run's detail
- **THEN** the UI SHALL display the run's reasoning, the model that produced it, its research (queries and results), the trades it opened, and the positions it closed

#### Scenario: Inspect a run's trend-decision context

- **WHEN** a user opens the detail of a run that recorded trend-decision context
- **THEN** the UI SHALL display the candidates filtered out by the trend gate with their reasons and the indicator annotations handed to the AI for the surviving candidates and the holdings (with reversal flags)

#### Scenario: Run without trend-decision context

- **WHEN** a user opens the detail of a run that recorded no trend-decision context
- **THEN** the UI SHALL omit the trend-decision section without error

### Requirement: Session value history chart

The paper-trading session view SHALL render a line chart of the session's total
portfolio value over time from its daily value-history snapshots, and SHALL overlay
on the same chart a second line for the session's benchmark — a buy-and-hold of the
session's allocated capital in the benchmark, rebased to start equal to the session's
value — so the two curves can be compared directly. When the benchmark value is
unavailable for the session's history, the view SHALL render the portfolio-value line
alone without error. When the session has fewer than two snapshots the view SHALL show
a placeholder indicating there is not yet enough history to chart, rather than a broken
or empty chart. While the value history is loading or fails to load, the view SHALL show
a loading or error state consistent with the page's other panels.

The chart SHALL **carry each line's last recorded value forward** across dates on
which the session has no snapshot — weekends and any other non-trading days — so the
plotted value on such a date equals the most recent snapshot on or before it, drawn as
a flat segment rather than a sloped line or a gap. The plotted axis SHALL extend to a
trailing horizon of the current day (US Eastern), so the latest weekend or other
non-trading day reads flat at the preceding trading day's value rather than ending the
line at the last stored snapshot. No value before a line's first snapshot SHALL be
synthesized. Carrying values forward SHALL NOT alter any stored snapshot; it only
affects what the chart draws.

When the chart is rendered, it SHALL display a **labelled x-axis** marking several
calendar dates spread across the plotted history — more than just the first and last
points — and a **labelled y-axis** marking portfolio value in USD, so a user can read
what any point on a line represents. Axis tick labels SHALL be rendered legibly (not
distorted by the chart's scaling). The chart SHALL also show a **legend** identifying
which line is the session's portfolio value and which line is the benchmark; when the
benchmark line is not drawn, the legend SHALL not imply a benchmark line is present.

The value history chart SHALL display an **end-of-day indicator** (for example, an "End
of day" badge beside the chart heading) communicating that the chart reflects end-of-day
value snapshots and that its latest point is the most recent snapshot (the prior close),
together with a brief explanatory hint that it can lag the live performance tiles
intraday. The indicator SHALL NOT change any plotted value.

When the chart is rendered with plottable history, it SHALL support **hover
inspection**: moving the pointer over the plot area SHALL identify the plotted snapshot
nearest the pointer's horizontal position and SHALL show a tooltip reporting that
snapshot's **date** and its **portfolio value** in USD, and — when a benchmark value
exists at that snapshot — the **benchmark value** in USD. The tooltip SHALL be rendered
legibly (not distorted by the chart's scaling) and SHALL be positioned near the hovered
point without being clipped out of the chart area. The chart MAY also mark the hovered
point visually (for example, a crosshair or dot). When the pointer leaves the plot area,
the tooltip SHALL be dismissed. Hover inspection SHALL NOT change any plotted value and
SHALL NOT appear when the placeholder, loading, or error state is shown.

#### Scenario: Chart renders with history

- **WHEN** a user opens a session that has at least two value snapshots
- **THEN** the view SHALL render a line chart of the session's total value over time

#### Scenario: Value carried forward over non-trading days

- **WHEN** an equity-only session's latest snapshot is a prior trading day and the current day is a weekend or other non-trading day
- **THEN** the view SHALL draw the value line flat from that snapshot forward to the current day at the same value, rather than ending the line at the last snapshot

#### Scenario: Chart marked as end-of-day

- **WHEN** a user views the session value history chart
- **THEN** the view SHALL show an end-of-day indicator on the chart communicating that it reflects end-of-day snapshots, with a brief hint that it can lag the live performance tiles intraday

#### Scenario: Benchmark overlaid on the chart

- **WHEN** a user opens a session whose value history includes benchmark values
- **THEN** the view SHALL overlay the benchmark line on the value chart alongside the session's total-value line

#### Scenario: Benchmark unavailable

- **WHEN** a session's value history has no benchmark values
- **THEN** the view SHALL render the session's total-value line alone without error

#### Scenario: Axes are labelled

- **WHEN** the value chart is rendered with enough history to plot
- **THEN** the view SHALL show several dated x-axis labels spread across the history — more than just the endpoints — and USD y-axis labels around the plot area

#### Scenario: Legend identifies each line

- **WHEN** the value chart is rendered
- **THEN** the view SHALL show a legend naming the portfolio-value line and, when it is drawn, the benchmark line, each keyed to its line's colour or style

#### Scenario: Hover reveals a snapshot's value and date

- **WHEN** a user moves the pointer over the rendered value chart
- **THEN** the view SHALL show a tooltip reporting the nearest snapshot's date and its portfolio value in USD, and the benchmark value in USD when a benchmark value exists at that snapshot

#### Scenario: Tooltip dismisses on leave

- **WHEN** the pointer leaves the value chart's plot area
- **THEN** the view SHALL dismiss the hover tooltip

#### Scenario: Not enough history

- **WHEN** a user opens a session that has fewer than two value snapshots
- **THEN** the view SHALL show a placeholder indicating there is not yet enough
  history to chart

#### Scenario: Loading and error states

- **WHEN** the session's value history is loading or fails to load
- **THEN** the view SHALL show a loading or error state instead of the chart

### Requirement: Archive controls for sessions and portfolios

The UI SHALL let a user archive and unarchive paper-trading sessions from the unified Portfolios area. The unified Portfolios list and the session detail view SHALL each offer an archive action for an eligible session and an unarchive action for an archived session; the session archive action SHALL be available only for a stopped session. The UI SHALL NOT present a separate portfolio-archive control — archiving is managed through the session. Archived sessions SHALL be hidden from the default Portfolios list, and the list SHALL provide a "Show archived" toggle that reveals archived sessions and visibly marks them as archived. After archiving or unarchiving, the list SHALL reflect the change without requiring a manual page reload.

#### Scenario: Archive a stopped session from the UI

- **WHEN** a user invokes the archive action on a stopped session
- **THEN** the UI SHALL archive the session and remove it from the default Portfolios list

#### Scenario: Show and unarchive archived items

- **WHEN** a user enables the "Show archived" toggle on the Portfolios list
- **THEN** the UI SHALL display archived sessions marked as archived and SHALL offer an unarchive action that restores a session to the default list

#### Scenario: Archive action limited to eligible items

- **WHEN** a user views a session that is active or paused
- **THEN** the UI SHALL NOT offer an enabled archive action for that session

### Requirement: Session detail syncs order state until terminal

When a user opens a paper-trading session's detail view, the UI SHALL request a
reconciliation of that session's order state so that displayed order statuses reflect
the latest broker information rather than only what was known at submission. While any
of the session's orders is in a non-terminal status, the UI SHALL keep refreshing the
session's order state on a recurring interval, and it SHALL stop refreshing once every
order has reached a terminal status. Reconciled statuses, fill prices, and updated
position values SHALL become visible without requiring a manual page reload.

#### Scenario: Reconcile on opening the session detail view

- **WHEN** a user opens a session's detail view
- **THEN** the UI SHALL request reconciliation of that session's orders and SHALL
  display the resulting order statuses and fills

#### Scenario: Poll while orders are non-terminal

- **WHEN** the session's detail view is open and at least one order is in a
  non-terminal status
- **THEN** the UI SHALL continue refreshing the session's order state on a recurring
  interval and reflect updates without a manual reload

#### Scenario: Stop polling once all orders are terminal

- **WHEN** every order in the open session has reached a terminal status
- **THEN** the UI SHALL stop the recurring refresh

### Requirement: Session performance KPI tile grid

The paper-trading session detail view SHALL present the session's live performance KPIs as headline tiles: current portfolio value, **unallocated (free) cash**, realised profit/loss, unrealised profit/loss, cumulative transaction fees, **daily average orders**, total return, Sharpe ratio, benchmark return, and excess return over the benchmark. The total return tile SHALL show both the absolute money amount and the percentage. The unallocated-cash tile SHALL show the session's free cash as a money amount. The benchmark-return tile SHALL show the benchmark's return as a percentage and identify the benchmark. The excess-return tile SHALL show the session's return minus the benchmark's return as a percentage. Monetary profit/loss, the total return, and the excess return SHALL be visually distinguished by sign (gain versus loss / outperformance versus underperformance). The transaction-fees tile SHALL show the cumulative fees paid as a money amount. The daily-average-orders tile SHALL show the session's average number of filled orders per snapshot day as a number, and SHALL display a clear "not yet available" state whenever the daily average orders is unavailable because the session has no recorded daily value snapshots. The Sharpe tile SHALL display a clear "not yet available" state, with a brief explanatory hint, whenever the Sharpe ratio has not yet been computed because the session lacks sufficient history. The benchmark-return and excess-return tiles SHALL display a clear "not yet available" state whenever the benchmark figures are unavailable. The tiles SHALL reflect the values returned by the session KPI summary each time the view loads.

The performance KPI tiles section SHALL display a **live-data indicator** (for example, a "Live" badge beside the section heading) communicating that the tiles reflect current broker quotes as of when the summary was loaded, together with a brief explanatory hint that the figures are marked to market and can differ from the end-of-day value chart intraday. The indicator SHALL NOT change any tile value.

The headline performance tiles (current value, unallocated cash, realised P&L, unrealised P&L, transaction fees, daily average orders, total return, Sharpe ratio, benchmark return, and excess return) SHALL be laid out as a compact grid of up to five tiles per row so the ten performance tiles occupy two rows on a wide viewport, and the KPI tiles SHALL use a reduced tile and font size relative to the prior layout while remaining legible and responsive on narrow viewports.

#### Scenario: KPIs shown on the session page

- **WHEN** a user opens a paper-trading session
- **THEN** the view SHALL display tiles for current portfolio value, unallocated cash, realised P&L, unrealised P&L, cumulative transaction fees, daily average orders, total return, Sharpe ratio, benchmark return, and excess return using the session's live KPI summary

#### Scenario: Performance tiles marked as live

- **WHEN** a user views the session performance KPI tiles
- **THEN** the view SHALL show a live-data indicator on the tiles section communicating that the figures reflect current broker quotes, with a brief hint that they can differ from the end-of-day value chart intraday

#### Scenario: Performance tiles laid out as two compact rows

- **WHEN** a user views the session performance KPI tiles on a wide viewport
- **THEN** the ten performance tiles SHALL be arranged as a compact grid of up to five tiles per row (two rows) with a reduced tile and font size

#### Scenario: Unallocated cash tile

- **WHEN** the session KPI summary reports the session's unallocated cash
- **THEN** the view SHALL display an unallocated-cash tile showing the free cash as a money amount

#### Scenario: Total return shows amount and percentage

- **WHEN** the session KPI summary is displayed
- **THEN** the total return tile SHALL show the absolute money amount together with the percentage of allocated capital

#### Scenario: Benchmark and excess return shown

- **WHEN** the session KPI summary reports a benchmark return and excess return
- **THEN** the view SHALL display a benchmark-return tile (identifying the benchmark) and an excess-return tile as percentages

#### Scenario: Benchmark not yet available

- **WHEN** the session KPI summary reports the benchmark return and excess return as unavailable
- **THEN** the benchmark-return and excess-return tiles SHALL show a "not yet available" state instead of numeric values

#### Scenario: Gains and losses distinguished

- **WHEN** a session's realised P&L, unrealised P&L, total return, or excess return is positive or negative
- **THEN** the corresponding tile SHALL indicate the sign visually (gain versus loss)

#### Scenario: Sharpe not yet available

- **WHEN** the session KPI summary reports the Sharpe ratio as unavailable
- **THEN** the Sharpe tile SHALL show a "not yet available" state with a brief hint instead of a numeric value

#### Scenario: Transaction fees tile

- **WHEN** a session has accrued transaction fees
- **THEN** the session detail view SHALL display a tile showing the cumulative transaction fees as a money amount

#### Scenario: Daily average orders tile

- **WHEN** the session KPI summary reports a daily average orders value
- **THEN** the session detail view SHALL display a tile showing the session's average number of filled orders per snapshot day as a number

#### Scenario: Daily average orders not yet available

- **WHEN** the session KPI summary reports the daily average orders as unavailable
- **THEN** the daily-average-orders tile SHALL show a "not yet available" state instead of a numeric value

### Requirement: AI build form asset scope and default capital

The AI portfolio build form SHALL be shown in the portfolio creation dialog of the Portfolios page while AI is selected or no choice is offered (see "Choosing who manages a new portfolio") and presented in that modal dialog rather than rendered inline on the page, so the page is not cluttered by the form when the user is not building a portfolio; the modal SHALL be dismissible via an explicit close control, a click on the backdrop, and the Escape key. The build form SHALL NOT offer a choice to disable rebalancing entirely — every AI portfolio is enrolled in rebalancing automatically — but SHALL present the **rebalance cadence** as a radio group of exactly three options — daily, weekly, and monthly — from which the user MUST select exactly one before the form can be submitted; the form SHALL NOT pre-select a cadence on the user's behalf, and SHALL prevent submission until a cadence is chosen, then SHALL send the chosen cadence with the build request so the resulting session is rebalanced at that cadence. The AI portfolio build form SHALL let the user choose the portfolio's asset scope — stocks only, crypto only, or both — defaulting to both, and SHALL let the user choose the session's benchmark from the fixed benchmark catalog, defaulting to S&P 500. The form SHALL also let the user choose the session's **AI model** from the fixed model catalog, defaulting to the configured default model. The form SHALL also let the user opt the portfolio into the **technical-indicator trend strategy** via a toggle that defaults to **off**. The form SHALL also let the user opt the portfolio into **company fundamentals** via a toggle that defaults to **off**, which when enabled supplies the session's rebalance agent with per-ticker company financials. The form SHALL also let the user opt the portfolio into the **price-ML signal** via a toggle that defaults to **off**, which when enabled supplies the session's rebalance agent with a per-ticker learned price-direction estimate. The form SHALL also let the user opt the portfolio into **news sentiment** via a toggle that defaults to **off**, which when enabled supplies the session's rebalance agent with per-ticker recent-news tone. The form SHALL also let the user opt the portfolio into **including watchlist assets** via a toggle that defaults to **off**, which when enabled adds the user's watchlist-membership assets to the candidate universe the session's AI picks from. The form SHALL also let the user opt the portfolio into an **automatic hard stop-loss** via a toggle that defaults to **off**, and SHALL let the user set the **stop-loss threshold percentage** (defaulting to the configured default) that applies when the stop-loss is enabled; the threshold control MAY be hidden or disabled while the stop-loss toggle is off. The form SHALL also let the user opt the portfolio into **portfolio risk guardrails** via a toggle that defaults to **off**, and SHALL let the user set the guardrail parameters that apply when the guardrails are enabled — the **maximum percentage per asset**, the **maximum percentage per asset class**, the **minimum number of positions**, and the **maximum invested percentage** (cash buffer) — each defaulting to its configured default; the guardrail parameter controls MAY be hidden or disabled while the guardrail toggle is off. The form SHALL also let the user opt the portfolio into **learning feedback** via a toggle that defaults to **off**, which when enabled informs the session's rebalance agent of its own recent prior-run outcomes, and SHALL let the user set the **learning window** (number of recent days, defaulting to the configured default) that applies when learning feedback is enabled; the window control MAY be hidden or disabled while the learning-feedback toggle is off. The form's allocated-capital input SHALL default to the configured default amount (10,000). The chosen asset scope SHALL be sent with the build request so the resulting portfolio is restricted to the selected asset types, the chosen benchmark SHALL be sent with the build request so the session is compared against it, the chosen model SHALL be sent with the build request so the session's AI runs execute on it, the technical-indicator opt-in SHALL be sent with the build request so the resulting session applies (or omits) the trend strategy accordingly, the company-fundamentals opt-in SHALL be sent with the build request so the resulting session enables (or omits) the fundamentals block accordingly, the price-ML opt-in SHALL be sent with the build request so the resulting session enables (or omits) the price-ML block accordingly, the news-sentiment opt-in SHALL be sent with the build request so the resulting session enables (or omits) the sentiment block accordingly, the watchlist-inclusion opt-in SHALL be sent with the build request so the resulting session includes (or omits) watchlist assets in its candidate universe accordingly, the stop-loss opt-in and (when enabled) threshold SHALL be sent with the build request so the resulting session applies (or omits) the automatic stop-loss accordingly, and the risk-guardrail opt-in and (when enabled) its parameters SHALL be sent with the build request so the resulting session applies (or omits) the guardrails accordingly, and the learning-feedback opt-in and (when enabled) its window SHALL be sent with the build request so the resulting session enables (or omits) learning feedback accordingly.

#### Scenario: Opening the build form opens a modal

- **WHEN** a user activates the "New portfolio" control on the Portfolios page
- **THEN** the build form SHALL be presented in a modal dialog overlaying the page rather than inline

#### Scenario: Dismissing the build modal

- **WHEN** the build modal is open and the user activates its close control, clicks the backdrop, or presses the Escape key
- **THEN** the modal SHALL be dismissed and the Portfolios page SHALL be shown without the form

#### Scenario: Form offers no daily-rebalancing choice

- **WHEN** a user opens the AI portfolio build form
- **THEN** the form SHALL NOT present any control to disable rebalancing, and SHALL present a rebalance-cadence radio group of daily, weekly, and monthly from which exactly one must be selected, whose value is sent with the build request

#### Scenario: Default form values

- **WHEN** a user opens the AI portfolio build form
- **THEN** the capital input SHALL default to 10,000, the asset scope SHALL default to both (stocks and crypto), the benchmark SHALL default to S&P 500, the model SHALL default to the configured default model, the technical-indicator trend-strategy toggle SHALL default to off, the company-fundamentals toggle SHALL default to off, the price-ML toggle SHALL default to off, the news-sentiment toggle SHALL default to off, the include-watchlist-assets toggle SHALL default to off, the automatic stop-loss toggle SHALL default to off, the risk-guardrails toggle SHALL default to off, the learning-feedback toggle SHALL default to off, and the learning-window control SHALL default to the configured default, and the rebalance-cadence radio group SHALL have no option pre-selected

#### Scenario: Selecting an asset scope

- **WHEN** a user selects stocks only (or crypto only) and submits the build form
- **THEN** the UI SHALL send the selected asset scope with the build request

#### Scenario: Selecting a benchmark

- **WHEN** a user selects a benchmark from the catalog and submits the build form
- **THEN** the UI SHALL send the selected benchmark with the build request

#### Scenario: Selecting a model

- **WHEN** a user selects a model from the model catalog and submits the build form
- **THEN** the UI SHALL send the selected model with the build request so the resulting session's AI runs execute on it

#### Scenario: Opting into the technical-indicator trend strategy

- **WHEN** a user enables the technical-indicator trend-strategy toggle and submits the build form
- **THEN** the UI SHALL send the technical-indicator opt-in with the build request so the resulting session applies the trend strategy

#### Scenario: Leaving the trend strategy off

- **WHEN** a user submits the build form without enabling the technical-indicator toggle
- **THEN** the UI SHALL send the build request with the opt-in off so the resulting session does not apply the trend strategy

#### Scenario: Opting into company fundamentals

- **WHEN** a user enables the company-fundamentals toggle and submits the build form
- **THEN** the UI SHALL send the company-fundamentals opt-in with the build request so the resulting session supplies the fundamentals block to its rebalance agent

#### Scenario: Leaving company fundamentals off

- **WHEN** a user submits the build form without enabling the company-fundamentals toggle
- **THEN** the UI SHALL send the build request with the fundamentals opt-in off so the resulting session supplies no fundamentals block

#### Scenario: Opting into the price-ML signal

- **WHEN** a user enables the price-ML toggle and submits the build form
- **THEN** the UI SHALL send the price-ML opt-in with the build request so the resulting session supplies the price-ML block to its rebalance agent

#### Scenario: Leaving the price-ML signal off

- **WHEN** a user submits the build form without enabling the price-ML toggle
- **THEN** the UI SHALL send the build request with the price-ML opt-in off so the resulting session supplies no price-ML block

#### Scenario: Opting into news sentiment

- **WHEN** a user enables the news-sentiment toggle and submits the build form
- **THEN** the UI SHALL send the news-sentiment opt-in with the build request so the resulting session supplies the sentiment block to its rebalance agent

#### Scenario: Leaving news sentiment off

- **WHEN** a user submits the build form without enabling the news-sentiment toggle
- **THEN** the UI SHALL send the build request with the news-sentiment opt-in off so the resulting session supplies no sentiment block

#### Scenario: Opting into including watchlist assets

- **WHEN** a user enables the include-watchlist-assets toggle and submits the build form
- **THEN** the UI SHALL send the watchlist-inclusion opt-in with the build request so the resulting session includes the user's watchlist-membership assets in its candidate universe

#### Scenario: Leaving watchlist assets off

- **WHEN** a user submits the build form without enabling the include-watchlist-assets toggle
- **THEN** the UI SHALL send the build request with the watchlist-inclusion opt-in off so the resulting session's candidate universe excludes watchlist-membership assets

#### Scenario: Opting into the automatic stop-loss

- **WHEN** a user enables the automatic stop-loss toggle, sets a threshold percentage, and submits the build form
- **THEN** the UI SHALL send the stop-loss opt-in and the chosen threshold with the build request so the resulting session applies the automatic stop-loss

#### Scenario: Leaving the stop-loss off

- **WHEN** a user submits the build form without enabling the automatic stop-loss toggle
- **THEN** the UI SHALL send the build request with the stop-loss off so the resulting session does not apply an automatic stop-loss

#### Scenario: Opting into the risk guardrails

- **WHEN** a user enables the risk-guardrails toggle, sets the maximum-per-asset, maximum-per-class, minimum-positions, and maximum-invested values, and submits the build form
- **THEN** the UI SHALL send the guardrail opt-in and the chosen parameters with the build request so the resulting session applies the guardrails

#### Scenario: Leaving the guardrails off

- **WHEN** a user submits the build form without enabling the risk-guardrails toggle
- **THEN** the UI SHALL send the build request with the guardrails off so the resulting session applies no allocation caps

#### Scenario: Opting into learning feedback

- **WHEN** a user enables the learning-feedback toggle, sets a learning window, and submits the build form
- **THEN** the UI SHALL send the learning-feedback opt-in and the chosen window with the build request so the resulting session enables learning feedback with that window

#### Scenario: Leaving learning feedback off

- **WHEN** a user submits the build form without enabling the learning-feedback toggle
- **THEN** the UI SHALL send the build request with learning feedback off so the resulting session does not apply learning feedback

#### Scenario: Selecting a rebalance cadence

- **WHEN** a user selects one of the daily, weekly, or monthly cadence radio options and submits the build form
- **THEN** the UI SHALL send the selected cadence with the build request

#### Scenario: Cadence selection is required to submit

- **WHEN** a user attempts to submit the build form without having selected a rebalance cadence
- **THEN** the form SHALL prevent submission until the user selects exactly one cadence

### Requirement: Switch a session's benchmark from the detail view

The paper-trading session detail view SHALL let the user change the session's benchmark to any benchmark in the fixed catalog at any time, presenting the available benchmarks for selection with the session's current benchmark shown as selected. On confirming a change, the UI SHALL request the change and, on success, refresh the session's benchmark-dependent figures (value-history benchmark line and benchmark/excess-return KPI tiles) to reflect the new benchmark. While the change is in flight the control SHALL indicate progress, and a failed change SHALL surface an error without leaving the view in an inconsistent state.

#### Scenario: Change the benchmark from the detail view

- **WHEN** a user selects a different benchmark on the session detail view and confirms
- **THEN** the UI SHALL request the change and, on success, refresh the chart benchmark line and the benchmark and excess-return tiles to the new benchmark

#### Scenario: Current benchmark preselected

- **WHEN** a user opens the benchmark control on the session detail view
- **THEN** the control SHALL present the catalog benchmarks with the session's current benchmark selected

#### Scenario: Failed change surfaces an error

- **WHEN** a benchmark change request fails
- **THEN** the UI SHALL surface an error and leave the session's displayed benchmark unchanged

### Requirement: Show and switch a session's asset scope from the detail view

The paper-trading session detail view SHALL display the session's current asset scope (stocks, crypto, or both) as a labeled fact alongside the session's other configuration facts. For rules-based portfolios the scope SHALL be shown as stocks without a control to change it. For all other sessions the detail view SHALL let the user change the session's scope to any supported scope at any time, presenting the available scopes for selection with the session's current scope shown as selected. When the selected scope change would liquidate currently-held positions — a narrowing that excludes the asset class of one or more open positions — the UI SHALL warn the user that those holdings will be sold and SHALL require the user to explicitly confirm before the change is requested; if the user does not confirm, no change SHALL be requested and the session's displayed scope SHALL remain unchanged. A scope change that would liquidate nothing (a widening, or a narrowing that excludes no held position) SHALL NOT require such a warning. On confirming a change, the UI SHALL request the change and, on success, refresh the session's scope-dependent figures (at least the displayed scope and the session's value and KPI figures, which a narrowing liquidation can move). While the change is in flight the control SHALL indicate progress, and a failed change SHALL surface an error without leaving the view in an inconsistent state.

#### Scenario: Scope shown on the detail view

- **WHEN** a user opens a paper-trading session's detail view
- **THEN** the view SHALL display the session's current asset scope (stocks, crypto, or both)

#### Scenario: Change the scope from the detail view

- **WHEN** a user selects a different scope on the session detail view and confirms
- **THEN** the UI SHALL request the change and, on success, refresh the displayed scope and the session's value/KPI figures

#### Scenario: Warn and confirm before a narrowing that liquidates holdings

- **WHEN** a user selects a scope change that would sell one or more currently-held positions whose asset class the new scope excludes
- **THEN** the UI SHALL warn the user that those holdings will be liquidated and SHALL request the change only after the user explicitly confirms

#### Scenario: Declining the warning cancels the change

- **WHEN** the UI warns about a liquidating scope change and the user does not confirm
- **THEN** the UI SHALL NOT request the change and the session's displayed scope SHALL remain unchanged

#### Scenario: Non-liquidating change needs no warning

- **WHEN** a user selects a scope change that would sell no currently-held position (a widening, or a narrowing that excludes nothing held)
- **THEN** the UI SHALL request the change without requiring a liquidation warning

#### Scenario: Current scope preselected

- **WHEN** a user opens the scope control on the session detail view
- **THEN** the control SHALL present the supported scopes with the session's current scope selected

#### Scenario: Failed change surfaces an error

- **WHEN** a scope change request fails
- **THEN** the UI SHALL surface an error and leave the session's displayed scope unchanged

#### Scenario: Fixed scope of a rules-based portfolio

- **WHEN** a user opens the detail view of a rules-based portfolio
- **THEN** the scope SHALL be shown as stocks and no scope control SHALL be offered

### Requirement: Monetary values displayed in USD

The application SHALL display monetary values in US dollars (`$`), consistent with the brokerage's settlement currency, across all views (including capital amounts, P&L figures, portfolio value, and KPI tiles).

#### Scenario: Money rendered as USD

- **WHEN** the UI displays a monetary amount
- **THEN** it SHALL be formatted as US dollars with a `$` symbol rather than another currency

### Requirement: Paper-trading session comparison chart

The paper-trading session list view SHALL display a **performance-comparison chart** that overlays every non-archived session (active, paused, stopped) on a shared time axis, so a user can compare sessions and see which performs best. The chart SHALL plot one line per session that has at least two value points, sharing a single y-scale across all plotted lines, and SHALL show a **legend** mapping each line's color to its session label. The chart's lines and its legend SHALL be ordered by session creation date, oldest first, and each session's color SHALL be keyed to the session's stable identity so a given session keeps the same color across renders. Sessions with fewer than two value points SHALL appear in the legend but SHALL NOT be plotted. The chart SHALL offer a **metric toggle** with two views, defaulting to the return view:

- **Return %** (default): each session's line SHALL be its cumulative total-return percentage, computed from the session's total value relative to its allocated capital, so sessions with different allocated capital and start dates are compared fairly and the highest line is the best performer.
- **Value ($)**: each session's line SHALL be its absolute total portfolio value in USD.

Each plotted session's line SHALL **carry its last recorded value forward** across dates on which that session has no value point — weekends and any other non-trading days — so the line is drawn flat at the preceding trading day's value rather than ending early or sloping across the gap. The chart's shared time axis SHALL span the union of all plotted sessions' dates extended to a trailing horizon of the current day (US Eastern), so that a session whose latest point is an earlier trading day (for example an equity-only session with no weekend snapshots) stays plotted — flat — alongside sessions that do have more recent points (for example sessions holding crypto, which is valued on weekends). No value before a session's first value point SHALL be synthesized, and a session with fewer than two value points SHALL remain legended-but-not-plotted. Carrying values forward SHALL affect only what the chart draws, not any stored data.

When the chart plots at least one line, it SHALL display a **labelled x-axis** marking several calendar dates spread across the shared time axis — more than just the first and last points — and a **labelled y-axis** whose tick labels match the active metric — percentages in the Return % view and USD amounts in the Value $ view — and the y-axis labels SHALL update when the metric toggle switches. Axis tick labels SHALL be rendered legibly (not distorted by the chart's scaling).

When the chart plots at least one line, it SHALL support **hover inspection**: moving the pointer over the plot area SHALL identify the plotted point nearest the pointer across all plotted session lines and SHALL show a tooltip reporting that point's **session label**, its **date**, and its **value** formatted for the active metric — a percentage in the Return % view and a USD amount in the Value $ view. The tooltip SHALL be rendered legibly (not distorted by the chart's scaling) and SHALL be positioned near the hovered point without being clipped out of the chart area. The chart MAY also mark the hovered point visually. When the pointer leaves the plot area, the tooltip SHALL be dismissed. Hover inspection SHALL NOT change any plotted value and SHALL NOT appear when the insufficient-data placeholder, loading, or error state is shown.

When no non-archived session has enough value points to plot, the chart SHALL show an insufficient-data placeholder rather than an empty plot area. The chart SHALL show its own loading and error states while the comparison data is being fetched or if the fetch fails.

#### Scenario: Comparison chart overlays non-archived sessions

- **WHEN** a user opens the paper-trading session list and multiple non-archived sessions each have at least two value points
- **THEN** the chart SHALL render one line per such session on a shared y-scale with a legend identifying each session by its label

#### Scenario: Equity-only session stays plotted flat over a weekend

- **WHEN** one plotted session's latest value point is a Friday (an equity-only session with no weekend snapshots) while another plotted session has later weekend value points
- **THEN** the chart SHALL extend the equity-only session's line flat from Friday across the weekend at its Friday value, so it remains visible and comparable rather than ending at Friday

#### Scenario: Lines and legend are ordered oldest-created first

- **WHEN** the comparison chart renders lines for several sessions
- **THEN** the chart's lines and its legend SHALL be ordered by session creation date, oldest first

#### Scenario: Toggle between return % and absolute value

- **WHEN** a user switches the metric toggle from the default return view to the value view
- **THEN** the chart SHALL re-plot each session's line as its absolute portfolio value in USD, and switching back SHALL re-plot cumulative total-return percentage

#### Scenario: Return view is the default

- **WHEN** the comparison chart first renders
- **THEN** it SHALL show the cumulative total-return percentage view by default

#### Scenario: Axes are labelled and track the metric

- **WHEN** the comparison chart plots at least one line
- **THEN** the view SHALL show several dated x-axis labels spread across the time axis — more than just the endpoints — and y-axis labels formatted as percentages in the Return % view and as USD amounts in the Value $ view, and the y-axis labels SHALL change when the metric toggle is switched

#### Scenario: Hover reveals the nearest series point

- **WHEN** a user moves the pointer over the rendered comparison chart
- **THEN** the view SHALL show a tooltip reporting the nearest plotted point's session label, its date, and its value formatted as a percentage in the Return % view or a USD amount in the Value $ view

#### Scenario: Tooltip value tracks the metric toggle

- **WHEN** a user hovers the comparison chart and then switches the metric toggle
- **THEN** the hover tooltip's value SHALL be formatted for the active metric — a percentage in the Return % view and a USD amount in the Value $ view

#### Scenario: Tooltip dismisses on leave

- **WHEN** the pointer leaves the comparison chart's plot area
- **THEN** the view SHALL dismiss the hover tooltip

#### Scenario: Session with too little history is legended but not plotted

- **WHEN** a non-archived session has fewer than two value points
- **THEN** that session SHALL appear in the legend but SHALL NOT be drawn as a line

#### Scenario: Insufficient data placeholder

- **WHEN** no non-archived session has at least two value points
- **THEN** the chart SHALL display an insufficient-data placeholder instead of an empty plot

#### Scenario: Loading and error states

- **WHEN** the comparison data is loading, or the request fails
- **THEN** the chart SHALL show a loading indicator while pending and an error state on failure, rather than a blank or broken chart

### Requirement: Stable paper-trading session ordering and per-portfolio chart color

Paper-trading sessions SHALL be presented in one stable, predictable order everywhere they are listed or plotted, and each session SHALL keep one stable color in the comparison chart, so a returning user can recognise a given portfolio by its position and its color rather than seeing them reshuffle between visits.

The paper-trading **session list** SHALL order sessions by their creation date, oldest first. This order SHALL NOT depend on when a session was last updated, rebalanced, or otherwise touched, so adding a new session appends it at the end rather than reordering the existing ones.

The **comparison chart's lines and its legend** SHALL be ordered by session creation date, oldest first, consistent with the session list.

Each session's **line color** in the comparison chart SHALL be derived from the session's own stable identity, not from its position in the current render. The same session SHALL therefore be drawn in the same color across page visits and regardless of which other sessions are currently plotted or which sessions are archived.

#### Scenario: Session list is ordered oldest-created first

- **WHEN** a user views the paper-trading session list with multiple sessions
- **THEN** the sessions SHALL be ordered by creation date, oldest first, independent of when each was last updated

#### Scenario: A new session appends without reordering

- **WHEN** a new session is created and the user reloads the session list
- **THEN** the new session SHALL appear at the end of the list and the existing sessions SHALL keep their previous relative order

#### Scenario: Comparison chart order matches the list

- **WHEN** the comparison chart renders lines for several sessions
- **THEN** the chart's lines and its legend SHALL be ordered by session creation date, oldest first, consistent with the session list

#### Scenario: A portfolio keeps its color across visits

- **WHEN** a user views the comparison chart, leaves, and returns — or when the set of plotted sessions changes (for example a session is archived)
- **THEN** each session that is still plotted SHALL be drawn in the same color as before, because its color is keyed to the session's stable identity rather than its render position

### Requirement: Session-detail drawdown and trade-effectiveness KPI tiles

The paper-trading session-detail page SHALL display KPI tiles for the session's maximum drawdown, win rate, average win, average loss, best trade, and worst trade, alongside the existing session KPI tiles. Each tile SHALL render its metric using the value from the session KPI read, formatting maximum drawdown and win rate as percentages and the average/best/worst trade figures as currency amounts. When a metric is reported as absent, its tile SHALL render a neutral placeholder rather than a misleading numeric value. These tiles SHALL appear on the session-detail page only and SHALL NOT be added to the multi-session comparison list.

#### Scenario: Tiles show the new metrics

- **WHEN** a user views the detail page for a session whose KPI read returns maximum drawdown, win rate, and trade-effectiveness figures
- **THEN** the page SHALL display tiles for maximum drawdown and win rate as percentages and for average win, average loss, best trade, and worst trade as currency amounts

#### Scenario: Absent metric shows a placeholder

- **WHEN** a user views the detail page for a session whose KPI read reports one or more of these metrics as absent
- **THEN** each affected tile SHALL display a neutral placeholder instead of a numeric value

### Requirement: Asset-composition donut charts

The Assets page SHALL present the asset universe's composition by category and by sector each as a donut (ring) chart. Each chart SHALL render one slice per breakdown entry, with the slice's angular size proportional to that entry's share of the breakdown's total count, and SHALL display the breakdown's total count at its center. The two charts SHALL be rendered as equal-sized tiles.

Slice identity SHALL be revealed on hover or keyboard focus rather than through a persistent legend: hovering or focusing a slice SHALL reveal that entry's human-readable label, its exact count, and its percentage of the breakdown's total. The percentage SHALL be computed on the client from the counts; the charts SHALL NOT require any new data from the metrics endpoint.

When a breakdown has no entries, the page SHALL show an empty-state message in place of the chart rather than an empty or broken chart.

The Dashboard SHALL NOT render these asset-composition donut charts.

#### Scenario: Composition shown as equal-sized donut charts on the Assets page

- **WHEN** a user opens the Assets page and the asset universe has categorized and sectored assets
- **THEN** the UI SHALL render the by-category and by-sector breakdowns each as a donut chart whose slices are sized by each entry's share of the total, with the total count shown at the center, and the two charts SHALL be equal-sized tiles

#### Scenario: Slice hover reveals exact value and percentage

- **WHEN** a user hovers or focuses a slice of a breakdown donut chart
- **THEN** the UI SHALL show that entry's human-readable label, its exact count, and its percentage of the breakdown's total

#### Scenario: No persistent legend

- **WHEN** a breakdown donut chart is displayed
- **THEN** the chart SHALL NOT render a persistent list mapping each slice's color to its label; slice identity is available only on hover or keyboard focus

#### Scenario: Percentages sum across the breakdown

- **WHEN** a breakdown donut chart is displayed
- **THEN** each slice's percentage SHALL be that entry's count divided by the sum of all entries' counts in the breakdown, derived on the client without additional data from the metrics endpoint

#### Scenario: Empty breakdown

- **WHEN** a breakdown has no entries
- **THEN** the UI SHALL show an empty-state message instead of a donut chart

#### Scenario: Dashboard no longer shows the donut charts

- **WHEN** a user opens the Dashboard
- **THEN** the asset-composition donut charts SHALL NOT appear there

### Requirement: Dashboard global range selector

The Dashboard SHALL present a single range selector offering the choices `1D`, `1W`, `1M`, `YTD`, `1Y`, and `Max`, with one range active at a time. Changing the selected range SHALL drive every range-dependent section of the Dashboard (performance tiles, equity curve, portfolio leaderboard, automation failed-run count, recent activity, and universe performers) so that the whole view answers for the same horizon. The universe balance summary is range-independent and SHALL NOT change with the selector. The point-in-time current portfolio value is range-independent and SHALL NOT change with the selector. The range selector SHALL be presented in association with the range-scoped performance region (rather than only beside the page title) so that its scope — the range-dependent figures, not the point-in-time current value or the current-composition universe balance — is evident to the user.

#### Scenario: Selecting a range updates the whole dashboard

- **WHEN** a user selects a different range
- **THEN** the performance tiles, equity curve, leaderboard, recent activity, and universe performers SHALL all refresh to that range while the universe balance summary and the point-in-time current value stay unchanged

#### Scenario: Selector presented with the performance region

- **WHEN** the Dashboard renders the range selector
- **THEN** it SHALL be presented in association with the range-scoped performance region so its governance over the range-dependent figures is evident, rather than implying it governs the point-in-time current value or the current-composition universe balance

### Requirement: Dashboard aggregate performance tiles

The Dashboard SHALL present, for the active sessions currently selected in the equity curve, a point-in-time value band of **four** figures, marked as current/live and shown separately from the range-scoped performance tiles: the aggregate **current portfolio value** (the summed current value of the selected sessions), the aggregate **since-inception total return** as a percentage, the aggregate **since-inception lifetime profit/loss** as a dollar amount, and the aggregate **since-inception return versus benchmark** as an excess-return percentage. These four figures are point-in-time and SHALL reflect the current portfolio selection but SHALL NOT change with the range. The value band SHALL span the full page width and lay the four tiles out responsively (dividing the width on wide viewports, stacking on narrow ones).

The aggregate since-inception total return SHALL be the summed current value of the selected sessions minus their summed contributed capital, divided by their summed contributed capital, where a session's contributed capital is the sum of its capital contributions (opening capital plus any later capital increases). The aggregate lifetime profit/loss SHALL be the summed current value minus the summed contributed capital. The aggregate return versus benchmark SHALL be the aggregate since-inception total return minus the aggregate benchmark buy-and-hold return, where the benchmark leg sums, over the selected sessions, each session's since-inception buy-and-hold of its contributions in its **own** benchmark; when any selected session lacks a priceable benchmark value, the return-versus-benchmark tile SHALL show a clear "not yet available" state rather than a figure. The total return, lifetime profit/loss, and return-versus-benchmark figures SHALL be visually distinguished by sign (gain versus loss; outperformance versus underperformance).

The Dashboard SHALL also present range-scoped performance tiles showing, over the selected range, the summed realised profit/loss, the summed unrealised profit/loss, the money-weighted return, and the fees incurred within the range, grouped together under an indication of the active range. The summed realised and unrealised tiles SHALL use the per-session range-relative realised and unrealised profit/loss summed across the selected sessions, and SHALL be visually distinguished by sign (gain versus loss). The range-scoped tiles SHALL reflect the current portfolio selection and the selected range; the point-in-time value band SHALL reflect the current selection but SHALL NOT change with the range. The realised and unrealised figures are shown as two independent amounts and are not presented as an additive breakdown of the range return.

#### Scenario: Current value shown as point-in-time

- **WHEN** the Dashboard renders the aggregate performance tiles
- **THEN** the aggregate current portfolio value SHALL be shown in the point-in-time value band, separately from the range-scoped tiles, and marked as a current/live figure that does not change when the range changes

#### Scenario: Value band presents four point-in-time figures

- **WHEN** the Dashboard renders the point-in-time value band for the selected sessions
- **THEN** it SHALL present four live tiles — aggregate current value, aggregate since-inception total return percentage, aggregate since-inception lifetime profit/loss amount, and aggregate since-inception return versus benchmark — spanning the full page width

#### Scenario: Value-band figures are range-independent

- **WHEN** a user changes the range
- **THEN** the four point-in-time value-band figures SHALL NOT change, while the range-scoped tiles recompute for the new range

#### Scenario: Value-band figures reflect the selection

- **WHEN** a user changes the set of selected portfolios
- **THEN** the aggregate current value, total return, lifetime profit/loss, and return versus benchmark SHALL recompute over the newly selected sessions from already-fetched data without a new request

#### Scenario: Since-inception figures distinguished by sign

- **WHEN** the aggregate since-inception total return, lifetime profit/loss, or return versus benchmark for the selected sessions is positive or negative
- **THEN** the corresponding tile SHALL indicate the sign visually (gain versus loss; outperformance versus underperformance)

#### Scenario: Return versus benchmark unavailable

- **WHEN** any selected session has no priceable since-inception benchmark value
- **THEN** the return-versus-benchmark tile SHALL show a clear "not yet available" state rather than a figure

#### Scenario: Tiles reflect range and selection

- **WHEN** a user changes the range or the set of selected portfolios
- **THEN** the range-scoped tiles SHALL recompute to show summed range realised P&L, summed range unrealised P&L, money-weighted range return, and range fees for the selected sessions, grouped under an indication of the active range

#### Scenario: Realised and unrealised tiles distinguished by sign

- **WHEN** the summed range realised or unrealised profit/loss for the selected sessions is positive or negative
- **THEN** the corresponding tile SHALL indicate the sign visually (gain versus loss)

### Requirement: Dashboard combined equity curve

The Dashboard SHALL present a combined equity curve as a single line equal to the summed value of the selected active sessions over the selected range, on a common date axis. The selectable sessions SHALL include AI paper-trading sessions, manually created strategy-bot sessions and bot orchestrators, each visually badged by its kind (AI, bot or orchestrator) in the selection list; an orchestrator is one selectable series covering its bots. A session SHALL contribute zero before its first recorded value (carry-forward thereafter). The common date axis SHALL span the union of the selected sessions' snapshot dates extended to a trailing horizon of the current day (US Eastern), so the combined line — and the benchmark lines described below — extend flat across trailing non-trading days (for example the current weekend) at their last known value rather than ending at the latest snapshot date. The Dashboard SHALL offer a selectable list of the active sessions, all selected by default, letting the user include or exclude each session; the selection SHALL also drive the hero tiles and the leaderboard. Toggling a session SHALL re-aggregate from already-fetched per-session data without issuing a new request per toggle. When no session is selected, the chart SHALL show an empty state instead of a line.

The chart SHALL also overlay **benchmark index lines** on the same dollar axis. It SHALL present a benchmark legend listing every index in the benchmark catalog, each individually selectable, with the S&P 500 selected by default and the others deselected. For each selected benchmark that has price data over the range, the chart SHALL draw a line equal to the **sum over the selected sessions of a buy-and-hold of each session's contributed capital in that index** — for each selected session, its opening capital is treated as invested in the index on the session's first date and each later capital increase as invested on its effective date, each held thereafter and valued forward by the index's price movement, and these per-session positions are summed on the common date axis. Consequently the benchmark line starts from zero before any selected session has opened and **steps up as each selected session opens** (and on each later capital increase), mirroring how the combined equity line aggregates, so the two curves are directly comparable in USD (no percent/dollar toggle). A selected benchmark that has no price data over the range SHALL draw no line, and its legend control SHALL be inert rather than erroring. Benchmark lines SHALL be visually distinguishable from the portfolio line and from one another. Toggling a benchmark SHALL add or remove its line without issuing a new request, and changing the session selection SHALL re-aggregate the benchmark lines over the newly selected sessions. When no session is selected, no benchmark lines SHALL be drawn (the empty state is shown instead).

When the equity curve plots a line, it SHALL support **hover inspection**: moving the pointer over the plot area SHALL identify the plotted point nearest the pointer's horizontal position and SHALL show a tooltip reporting that point's **date**, the **summed equity value** in USD at that point, and the aggregated USD value of each currently-drawn benchmark line at that point. The tooltip SHALL be rendered legibly (not distorted by the chart's scaling) and SHALL be positioned near the hovered point without being clipped out of the chart area. The chart MAY also mark the hovered point visually. When the pointer leaves the plot area, the tooltip SHALL be dismissed. Hover inspection SHALL NOT change any plotted value and SHALL NOT appear when the empty state is shown.

#### Scenario: Summed line over selected sessions

- **WHEN** the Dashboard renders the equity curve with one or more sessions selected
- **THEN** it SHALL plot a single line equal to the sum of the selected sessions' values across the range, each session contributing zero before its first recorded value

#### Scenario: Selection list badges AI and bot sessions

- **WHEN** the Dashboard renders the session selection list and both AI sessions and strategy-bot sessions are active
- **THEN** each selectable session SHALL be badged by its kind (AI or bot), and selecting a bot session SHALL include it in the summed equity line like any other session

#### Scenario: Combined line extends flat over a trailing weekend

- **WHEN** the latest snapshot among the selected sessions is a prior trading day and the current day is a weekend or other non-trading day
- **THEN** the combined equity line and each drawn benchmark line SHALL extend flat from that date to the current day at their last known value, rather than ending at the latest snapshot date

#### Scenario: Toggling a session re-aggregates without refetch

- **WHEN** a user includes or excludes a session in the equity curve
- **THEN** the line, hero tiles, and leaderboard SHALL recompute from already-fetched data without a new request per toggle

#### Scenario: Benchmark legend defaults to S&P 500

- **WHEN** the Dashboard first renders the equity curve
- **THEN** it SHALL list every catalog benchmark in the legend with only the S&P 500 selected, and draw the S&P 500 line as the sum over the selected sessions of a buy-and-hold of each session's contributed capital in the S&P 500, stepping up as each selected session opens, alongside the portfolio line

#### Scenario: Toggling a benchmark adds or removes its line without refetch

- **WHEN** a user selects or deselects a benchmark in the legend
- **THEN** the chart SHALL add or remove that index's aggregated line using already-fetched data, without issuing a new request

#### Scenario: Benchmark lines re-rebase when the session selection changes

- **WHEN** a user changes which sessions are selected
- **THEN** each drawn benchmark line SHALL re-aggregate over the newly selected sessions, so excluding a session removes its contributed capital from the benchmark line just as it is removed from the equity line

#### Scenario: Benchmark without data over the range

- **WHEN** a selected benchmark has no price data over the selected range
- **THEN** the chart SHALL draw no line for it and its legend control SHALL be inert rather than erroring

#### Scenario: Hover reveals the summed value and date

- **WHEN** a user moves the pointer over the rendered combined equity curve
- **THEN** the view SHALL show a tooltip reporting the nearest point's date, the summed equity value in USD, and the aggregated USD value of each currently-drawn benchmark line at that point

#### Scenario: Tooltip dismisses on leave

- **WHEN** the pointer leaves the equity curve's plot area
- **THEN** the view SHALL dismiss the hover tooltip

#### Scenario: No sessions selected

- **WHEN** no session is selected
- **THEN** the equity curve SHALL show an empty state rather than a line, and SHALL draw no benchmark lines

#### Scenario: Orchestrator is one selectable series

- **WHEN** the dashboard renders with an active orchestrator that has deployed bots
- **THEN** the selection list SHALL show one entry badged as an orchestrator and no
  separate entries for its bots, and selecting it SHALL add the orchestrator's value to
  the summed equity line

### Requirement: Dashboard portfolio leaderboard

The Dashboard SHALL present a leaderboard table of the selected active sessions, sorted by return over the selected range in descending order (best first). The leaderboard SHALL include AI paper-trading sessions, manually created strategy-bot sessions and bot orchestrators, each row visually badged by its kind (AI, bot or orchestrator); bots deployed by an orchestrator SHALL NOT appear as rows of their own. Each row SHALL show the portfolio's name, current value, range realised profit/loss, range unrealised profit/loss, range return, and range fees, using the same money-weighted basis as the hero tiles, and SHALL link to that session's detail view (an AI row links to the paper-trading session detail; a bot row links to the bot session detail; an orchestrator row links to the orchestrator detail). The current value column SHALL be marked as a point-in-time/live figure, and the range-scoped columns (realised profit/loss, unrealised profit/loss, return, and fees) SHALL be visually grouped under an indication of the active range, so the user can tell the point-in-time value apart from the range-scoped figures. Return direction and the realised and unrealised profit/loss SHALL be visually distinguished by sign (for example gains and losses colored differently). Deselecting a session in the equity curve SHALL remove it from the leaderboard.

#### Scenario: Sessions ranked by range return

- **WHEN** the Dashboard renders the leaderboard for a range
- **THEN** it SHALL list the selected sessions sorted by range return descending, each row showing name, value, range realised profit/loss, range unrealised profit/loss, range return, and range fees, and linking to that session's detail view

#### Scenario: Leaderboard includes and badges bot rows

- **WHEN** the Dashboard renders the leaderboard and a strategy-bot session is selected
- **THEN** the bot session SHALL appear as a leaderboard row badged as a bot, ranked by its range return alongside AI sessions, linking to the bot session's detail view

#### Scenario: Leaderboard distinguishes point-in-time value from range columns

- **WHEN** the Dashboard renders the leaderboard
- **THEN** the current value column SHALL be marked as a point-in-time/live figure and the realised, unrealised, return, and fees columns SHALL be grouped under an indication of the active range

#### Scenario: Selection narrows the leaderboard

- **WHEN** a user deselects a session
- **THEN** that session SHALL no longer appear in the leaderboard

#### Scenario: Leaderboard shows the orchestrator, not its bots

- **WHEN** the leaderboard renders with an active orchestrator that has deployed bots
- **THEN** it SHALL show one row badged as an orchestrator, ranked by its range return and
  linking to the orchestrator's detail view, and SHALL NOT show its bots as separate rows

### Requirement: Dashboard automation panel

The Dashboard SHALL present an automation panel showing the latest rebalance run's status and relative time with a link to that run, an indicator when a run is currently in flight, the count of failed runs within the selected range, and the approximate next scheduled run. The next run SHALL be labeled as approximate.

#### Scenario: Automation health shown

- **WHEN** the Dashboard renders the automation panel
- **THEN** it SHALL show the latest rebalance run (status, relative time, link), an in-flight indicator when applicable, the failed-run count within the range, and an approximate next-run time

### Requirement: Dashboard recent activity feed

The Dashboard SHALL present a recent-activity feed listing AI runs (build, rebalance, close) across sessions within the selected range, newest first and capped at a maximum count. Each entry SHALL show its kind, status, session label, relative time, and a link to that run.

#### Scenario: Recent activity listed

- **WHEN** the Dashboard renders the recent-activity feed for a range
- **THEN** it SHALL list the most recent AI runs within that range, newest first and capped, each showing kind, status, session label, relative time, and a link to the run

### Requirement: Dashboard universe section

The Dashboard SHALL present a universe section with a range-independent balance summary per universe and range-dependent performers. Each SHALL name its universe and show the eligible versus ineligible split, the number of sectors represented, the largest sector's share, and the largest category's share, and SHALL be marked as reflecting the current composition rather than the selected range. The performers SHALL show the best and worst tracked assets by market return over the selected range, and SHALL carry an indication of the active range so that the user can see the balance does not change with the range.

#### Scenario: Balance summary and performers shown

- **WHEN** the Dashboard renders the universe section
- **THEN** it SHALL show the current eligibility split, sectors represented, and largest sector and category shares, alongside the best and worst tracked assets by market return over the selected range

#### Scenario: Performers follow the range

- **WHEN** a user changes the selected range
- **THEN** the best/worst performers SHALL update to that range while the balance summary stays unchanged

#### Scenario: Section distinguishes current-composition balance from range-scoped performers

- **WHEN** the Dashboard renders the universe section
- **THEN** the balance summary SHALL be marked as current composition and the best/worst performers SHALL carry an indication of the active range, so the differing scopes within the one section are evident

#### Scenario: Two universes have stocks

- **WHEN** both universes have stocks
- **THEN** the section SHALL show one named balance summary for each

### Requirement: Strategy bots navigation entry and views

The application shell SHALL provide a dedicated "Bots" navigation entry, distinct
from the paper-trading/portfolios entry, leading to a strategy-bots area with its
own create, list, and detail views. The create view SHALL be a dedicated bot build
form — separate from the AI portfolio build form — letting the user pick a strategy,
a **set of one or more equity assets from the universe**, an initial capital budget, a
benchmark, and the strategy's parameters (and optional take-profit / stop-loss). The
build form SHALL also let the user configure the **drawdown kill-switch threshold** — a
required, always-on control (not an enable/disable toggle) entered as a percentage,
defaulting to the configured default threshold so leaving it untouched preserves the
default behavior — and SHALL send it on creation so the user is not silently forced onto
the default. The asset selector SHALL be a **universe-backed, searchable picker** with typeahead over
eligible universe stocks that lets the user select multiple individual assets and also
offers a **"whole universe"** option; it SHALL NOT allow entering or creating any asset
that is not already in the universe. On successful creation the shell SHALL navigate to
the new bot's detail view. The list view SHALL show the user's bot sessions with their
key status and performance figures. The detail view SHALL show a single bot session's
KPI tiles, value chart, trade ledger, and its **current open positions** (which may be
several), reading from the strategy-bots endpoints. Bot creation and tracking SHALL be
reachable only through this area, not through the AI paper-trading views.

#### Scenario: Bots navigation entry present and distinct

- **WHEN** the application shell renders its navigation
- **THEN** it SHALL show a "Bots" entry distinct from the paper-trading/portfolios
  entry, leading to the strategy-bots area

#### Scenario: Dedicated bot build form

- **WHEN** the user opens the bot create view
- **THEN** it SHALL present a bot-specific build form (strategy, a universe-backed
  searchable multi-select asset picker with a whole-universe option, initial capital
  budget, benchmark, parameters, optional take-profit/stop-loss, and the drawdown
  kill-switch threshold), not the AI portfolio build form

#### Scenario: Configuring the drawdown kill-switch

- **WHEN** the user opens the bot build form and enters a drawdown kill-switch percentage
  and creates the bot
- **THEN** the form SHALL default the drawdown kill-switch field to the configured default
  threshold, SHALL reject a percentage outside the valid range (greater than 0 and less
  than 100) with an inline invalid hint that blocks submission, and SHALL send the entered
  percentage as the session's drawdown threshold on creation

#### Scenario: Picker admits only existing universe assets

- **WHEN** the user searches for and selects assets in the bot build form
- **THEN** the picker SHALL offer only eligible universe stocks and SHALL NOT allow
  submitting a symbol that is not already in the universe

#### Scenario: Creating a bot navigates to its detail view

- **WHEN** the user successfully creates a bot
- **THEN** the shell SHALL navigate to that bot's detail view

#### Scenario: Bot list and detail

- **WHEN** the user opens the Bots area and selects a bot
- **THEN** the list view SHALL show the user's bot sessions and the detail view SHALL
  show that bot's KPI tiles, value chart, trade ledger, and current open positions from
  the strategy-bots endpoints

### Requirement: Bot orchestrator navigation entry

The application shell SHALL provide an "Orchestrators" navigation entry, placed directly
after the "Bots" entry, leading to the bot-orchestrator area (its list, deploy form and
detail views). The entry SHALL indicate when it is the active view, like the other
navigation entries.

#### Scenario: Orchestrators entry follows Bots

- **WHEN** a user views the sidebar navigation
- **THEN** it SHALL show an "Orchestrators" entry directly after the "Bots" entry

#### Scenario: Orchestrators entry opens the orchestrator area

- **WHEN** a user selects the "Orchestrators" entry
- **THEN** the shell SHALL show the orchestrator list view and mark the entry as active

### Requirement: Orchestrator bots on the Bots list

The Bots list SHALL keep listing every bot session, including bots deployed by a bot
orchestrator, so each can still be opened. A bot deployed by an orchestrator SHALL be visibly
marked as such in the list, naming its orchestrator and linking to the orchestrator's detail
view. Every bot in the list and on its detail view SHALL be shown under its display name.

#### Scenario: Orchestrator bot is badged and linked

- **WHEN** the Bots list shows a bot deployed by the orchestrator "First Orchestrator"
- **THEN** its row SHALL carry a marker naming "First Orchestrator" that links to that
  orchestrator's detail view

#### Scenario: Manual bots carry no orchestrator marker

- **WHEN** the Bots list shows a manually created bot
- **THEN** its row SHALL carry no orchestrator marker

### Requirement: Strategy explanation navigation entry and page

The application shell SHALL offer, within the Bots area, a navigation affordance to a
**strategy guide index**, and SHALL mark it active when shown, consistent with the
shell's other navigation entries. The index SHALL list **every** strategy in the
strategy-bots catalog, each as an entry showing the strategy's display name and a short
blurb, and each SHALL link to that strategy's **own detail page**. The index SHALL also
document, **once**, the strategy-agnostic capital management and risk controls the bots
apply — ATR risk-based position sizing, the maximum per-name cap, the maximum number of
concurrent positions, the shared capital budget ceiling, take-profit, stop-loss, and the
drawdown kill-switch — in a readable grouped "Capital & risk" section; this documentation
SHALL NOT be repeated on the individual strategy pages.

Each **per-strategy detail page** SHALL resolve its strategy from the catalog by the
strategy key in its route and SHALL display that strategy's explanation text, accompanied
by an **illustrative chart** for strategies that have one (for the MA Crossover strategy,
a chart depicting a fast and a slow moving average with entry and exit markers at their
crossovers); a strategy with no illustrative chart SHALL render its explanation without
one. When the route names a strategy that is not in the catalog, the detail page SHALL
show a not-found state rather than a blank or broken page.

While the strategy catalog is loading, both the index and a detail page SHALL show a
loading state, and if the catalog request fails they SHALL show an error state rather than
a blank or broken page.

#### Scenario: Navigate to the strategy explanation page

- **WHEN** a user selects the strategy guide affordance in the Bots area
- **THEN** the application SHALL render the strategy guide index within the shell and mark
  the entry active without a full page reload

#### Scenario: Index lists every catalog strategy with links to its page

- **WHEN** the strategy guide index loads the strategy catalog successfully
- **THEN** it SHALL show an entry for each strategy in the catalog with its display name
  and blurb, and each entry SHALL link to that strategy's own detail page

#### Scenario: Strategy mechanic explained with an illustrative chart

- **WHEN** a user opens a strategy's detail page and the catalog loads successfully
- **THEN** it SHALL display that strategy's explanation text, and for a strategy that has
  an illustrative chart (such as MA Crossover) it SHALL show that chart with fast and slow
  moving averages and entry/exit markers at their crossovers; a strategy without a chart
  SHALL render the explanation without one

#### Scenario: Unknown strategy key shows a not-found state

- **WHEN** a strategy detail page is opened for a key that is not in the catalog
- **THEN** it SHALL show a not-found state rather than a blank or broken page

#### Scenario: Risk controls and capital management documented

- **WHEN** the strategy guide index is shown
- **THEN** it SHALL document ATR risk-based sizing, the per-name cap, the maximum
  concurrent positions, the shared budget ceiling, take-profit, stop-loss, and the
  drawdown kill-switch in a readable grouped section, documented once on the index and not
  duplicated on the individual strategy pages

#### Scenario: Loading and error states

- **WHEN** the strategy catalog is loading or the request fails
- **THEN** the index and detail pages SHALL show a loading state while pending and an error
  state on failure instead of the content

### Requirement: Technical Indicators navigation entry and info page

The application shell SHALL offer a top-level "Technical Indicators" navigation entry that opens a dedicated page, and SHALL mark it active when that page is shown, consistent with the shell's other navigation entries. The page SHALL present the configured technical-indicator setup as read-only information obtained from the backend configuration — not editable and not per-asset. It SHALL display the indicator set with each indicator's period/lookback parameters, the deterministic uptrend trend-gate rules and their thresholds (regime conditions, momentum conditions, the soft rising-volume bonus, and that a missing required indicator fails the gate), and the reversal-flag definitions and their thresholds, organised into readable grouped sections. While the configuration is loading the page SHALL show a loading state, and if the request fails it SHALL show an error state rather than a blank or broken page.

#### Scenario: Navigate to the Technical Indicators page

- **WHEN** a user selects the Technical Indicators navigation entry
- **THEN** the application SHALL render the Technical Indicators page within the shell and mark the entry active without a full page reload

#### Scenario: Configured setup displayed

- **WHEN** the Technical Indicators page loads the configuration successfully
- **THEN** it SHALL display the indicator set with their period/lookback parameters, the trend-gate rules and thresholds, and the reversal-flag definitions and thresholds in grouped sections

#### Scenario: Loading and error states

- **WHEN** the configuration is loading or the request fails
- **THEN** the page SHALL show a loading state while pending and an error state on failure instead of the configuration

### Requirement: Session-detail sector and category performance card

The paper-trading session detail view SHALL present a card showing the session's
performance attribution grouped by sector and by category, using the session's
sector/category performance breakdown. The card SHALL offer both groupings — by sector
and by category — and let the user view one at a time. For each group the card SHALL
display the group's total profit/loss as a money amount, its return as a percentage,
and a visual indication of the group's relative magnitude. Because a group's
profit/loss can be negative, the card SHALL use a sign-aware presentation (rows or
diverging bars with profit/loss distinguished by sign, consistent with the app's KPI
gain/loss styling) rather than a donut, which cannot represent negative contributions.
A group whose return is unavailable SHALL show a clear "not available" state for its
return instead of a numeric percentage. When the session has no positions to attribute,
the card SHALL show an empty state rather than an empty chart. The card SHALL reflect
the values returned by the breakdown each time the view loads.

#### Scenario: Performance card shown on the session page

- **WHEN** a user opens a paper-trading session that has positions
- **THEN** the view SHALL display a sector/category performance card listing each
  group's total P&L and return using the session's performance breakdown

#### Scenario: Switch between sector and category groupings

- **WHEN** the user toggles the card's grouping
- **THEN** the card SHALL show the performance grouped by sector or by category
  accordingly

#### Scenario: Gains and losses distinguished

- **WHEN** a group's total P&L is positive or negative
- **THEN** the card SHALL indicate the sign visually (gain versus loss), consistent with
  the app's KPI sign styling

#### Scenario: Group return unavailable

- **WHEN** a group's return is reported as unavailable
- **THEN** the card SHALL show a "not available" state for that group's return instead
  of a numeric percentage

#### Scenario: Empty state

- **WHEN** the session has no positions to attribute
- **THEN** the card SHALL show an empty state rather than an empty chart

### Requirement: System status view

The system SHALL provide a read-only "System Status" view, reachable from the shell navigation, that presents the status of each connected external backend (broker, web-search provider, market-data provider, AI model provider). For each backend the view SHALL show its name, whether it is configured, its non-secret identifier (such as broker mode, web-search provider, or model id), a clear reachable/unreachable/unavailable indication, and the probe latency when available; it SHALL NOT display any secret value. The view SHALL request fresh status on load, SHALL offer a manual refresh, and SHALL keep the status reasonably current by polling. While the status is first loading the view SHALL show a loading state, and if the status request itself fails the view SHALL show an error state and remain usable.

#### Scenario: View shows each backend's status

- **WHEN** a user opens the System Status view and the status loads
- **THEN** the view SHALL show, per backend, its name, configured state, non-secret identifier, a reachable/unreachable/unavailable indication, and its latency when available, without revealing any secret

#### Scenario: Manual refresh

- **WHEN** a user triggers the manual refresh on the System Status view
- **THEN** the view SHALL re-request the status and update the displayed results

#### Scenario: Loading and error states

- **WHEN** the status is loading for the first time, or the status request fails
- **THEN** the view SHALL show a loading indicator while pending and a meaningful error message on failure, remaining usable in either case

### Requirement: Increase a session's capital from the detail view

The paper-trading session detail view SHALL present, alongside the session's capital fact, a control that lets the user increase the session's capital by a positive amount. The control SHALL accept an amount, SHALL only permit increases (it SHALL NOT offer a withdrawal or a non-positive amount), and on confirmation SHALL request the increase. On success the UI SHALL refresh the session's capital-dependent figures (at least the displayed capital, the session's value and performance KPI tiles, and the value-history chart) so the added capital and its effect on returns are reflected. While the request is in flight the control SHALL indicate progress, and a failed request SHALL surface an error without leaving the view in an inconsistent state.

#### Scenario: Add capital from the detail view

- **WHEN** a user enters a positive amount in the add-capital control on the session detail view and confirms
- **THEN** the UI SHALL request the increase and, on success, refresh the displayed capital, the session's value/KPI tiles, and the value-history chart

#### Scenario: Non-positive amount is not submitted

- **WHEN** a user enters zero, a negative amount, or no amount in the add-capital control
- **THEN** the UI SHALL NOT request an increase

#### Scenario: In-flight progress indicated

- **WHEN** a capital-increase request is in flight
- **THEN** the control SHALL indicate progress

#### Scenario: Failed increase surfaces an error

- **WHEN** a capital-increase request fails
- **THEN** the UI SHALL surface an error and leave the session's displayed capital unchanged

### Requirement: Asset universe AI evaluation panel

The Assets page SHALL render an AI universe evaluation panel directly below the
asset-composition donut charts. The panel SHALL show the evaluation's markdown
narrative and its bulleted key findings together with the time it was generated,
SHALL display a clear outdated warning when the universe has changed since the
evaluation was generated, and SHALL provide a refresh control that regenerates the
evaluation. When no evaluation exists yet, the panel SHALL trigger generation on
first load and show a generating state until it completes.

The panel SHALL be collapsible. Its header (title, subtitle, and refresh control)
SHALL remain visible when collapsed, and a disclosure toggle SHALL show or hide the
panel body (the narrative, key findings, generation time, and the
outdated/generating/error/empty states). The panel SHALL default to expanded, and
the disclosure toggle SHALL expose its expanded or collapsed state to assistive
technology.

#### Scenario: Panel renders the evaluation under the donuts

- **WHEN** the Assets page loads and a current evaluation exists
- **THEN** a panel below the composition donuts shows the narrative, the key
  findings, and the time the evaluation was generated

#### Scenario: Outdated warning

- **WHEN** the current evaluation is reported as outdated
- **THEN** the panel displays a warning that the asset universe has changed since
  the evaluation was generated

#### Scenario: No warning when current

- **WHEN** the current evaluation is not outdated
- **THEN** the panel shows no outdated warning

#### Scenario: Manual refresh

- **WHEN** the operator activates the refresh control
- **THEN** the panel regenerates the evaluation, shows a loading state while it runs
  with the control disabled, and replaces the displayed evaluation when it completes

#### Scenario: First-load generation when empty

- **WHEN** the Assets page loads and no evaluation has ever been generated
- **THEN** the panel triggers generation and shows a generating state until the
  evaluation is available

#### Scenario: Body expanded by default

- **WHEN** the Assets page loads and the evaluation panel renders
- **THEN** the panel body is visible and the disclosure toggle reports an expanded
  state

#### Scenario: Collapse hides the body

- **WHEN** the operator activates the disclosure toggle while the panel is expanded
- **THEN** the panel body is hidden, the header and refresh control remain visible,
  and the toggle reports a collapsed state

#### Scenario: Expand shows the body again

- **WHEN** the operator activates the disclosure toggle while the panel is collapsed
- **THEN** the panel body is shown again and the toggle reports an expanded state

### Requirement: Live auto-refresh of portfolio value and P&L

The Dashboard overview, the Portfolios list, and a paper-trading session's detail performance KPIs SHALL auto-refresh their marked-to-market figures — current portfolio value, realised profit/loss, and unrealised profit/loss — on a recurring interval of approximately 30 seconds while the view is visible, so the figures track live quotes without a manual page reload. The recurring refresh SHALL pause while the view is not the active/foreground tab and SHALL resume when it becomes active again. The refresh SHALL update values in place without resetting the user's current range selection, portfolio selection, table paging, or scroll position, and SHALL NOT change the meaning of any figure — only its freshness. This auto-refresh is independent of, and additive to, the session detail's existing order-state reconciliation polling (which keys off non-terminal order statuses).

#### Scenario: Dashboard refreshes on an interval

- **WHEN** a user leaves the Dashboard open with the tab focused
- **THEN** the Dashboard SHALL re-fetch and update its current value and range profit/loss figures on a recurring ~30-second interval without a manual reload, preserving the selected range and portfolio selection

#### Scenario: Portfolios list refreshes on an interval

- **WHEN** a user leaves the Portfolios list open with the tab focused
- **THEN** the list SHALL re-fetch and update each row's current value, realised profit/loss, and unrealised profit/loss on a recurring ~30-second interval without a manual reload, preserving table paging

#### Scenario: Session detail KPIs refresh on an interval

- **WHEN** a user leaves a session's detail view open with the tab focused
- **THEN** the session's performance KPI tiles SHALL re-fetch and update their marked-to-market figures on a recurring ~30-second interval without a manual reload

#### Scenario: Refresh pauses when the view is backgrounded

- **WHEN** the tab showing the Dashboard, Portfolios list, or session detail is not the active foreground tab
- **THEN** the recurring auto-refresh SHALL pause and SHALL resume when the tab becomes active again

### Requirement: Dashboard figure-scope legibility

The Dashboard SHALL make visually clear, for every figure it presents, whether that figure is scoped to the selected range or is a point-in-time/current figure that does not change with the range, so a user understands why some numbers move when the range selector changes and others do not. The Dashboard SHALL organise its figures into three scopes and signal each scope to the user:

- **Range-scoped** figures — the aggregate and per-session realised profit/loss, unrealised profit/loss, return, and fees; the combined equity curve; the automation failed-run count; the recent-activity feed; and the universe best/worst performers — SHALL be presented grouped with the range-scoped performance region and SHALL carry an indication of the active range they cover.
- The **point-in-time current portfolio value** (net asset value) SHALL be presented separately from the range-scoped performance figures and marked as a current, live figure (as of now), consistent with the live-data indicator used elsewhere in the application.
- The **current-composition** universe balance summary (asset counts, eligible-versus-ineligible split, sectors represented, largest sector share, and largest category share) SHALL be marked as reflecting the current composition rather than the selected range.

The range selector SHALL be presented in association with the range-scoped performance region so that its governance over the range-scoped figures is evident, rather than implying it governs the point-in-time current value or the current-composition universe balance. Because the universe section mixes scopes — its balance summary is range-independent while its best/worst performers are range-scoped — the performers SHALL carry their own range indication even when shown alongside the range-independent balance summary.

#### Scenario: Range-scoped figures indicate the active range

- **WHEN** the Dashboard renders its range-scoped performance figures for a selected range
- **THEN** those figures SHALL be grouped together and SHALL carry an indication of the active range they cover

#### Scenario: Current value marked as point-in-time

- **WHEN** the Dashboard renders the aggregate current portfolio value
- **THEN** it SHALL be shown separately from the range-scoped performance figures and marked as a current/live figure that does not change with the range

#### Scenario: Universe balance marked as current composition

- **WHEN** the Dashboard renders the universe balance summary
- **THEN** it SHALL be marked as reflecting the current composition rather than the selected range

#### Scenario: Universe performers indicate the range within the composition section

- **WHEN** the Dashboard renders the universe best/worst performers alongside the range-independent balance summary
- **THEN** the performers SHALL carry their own indication of the active range, distinct from the current-composition balance summary

#### Scenario: Range selector reads as governing the performance figures

- **WHEN** the Dashboard renders the range selector
- **THEN** it SHALL be presented in association with the range-scoped performance region so a user can tell it governs the range-scoped figures and not the point-in-time current value or the current-composition universe balance

### Requirement: Session AI cost KPI tile

For AI-managed sessions, the session-detail performance KPI group SHALL include an "AI cost" tile that displays the session's cumulative AI cost in US dollars. When no cost value is available (the cost source is unconfigured, errored, or the session has no attributed spend), the tile SHALL render a neutral placeholder rather than a zero or an error. For rules-based portfolios the tile SHALL NOT be shown.

#### Scenario: Tile shows the cost when available

- **WHEN** the session KPIs include an AI cost value
- **THEN** the session-detail page shows an "AI cost" tile formatted as a USD amount

#### Scenario: Tile shows a placeholder when the cost is unavailable

- **WHEN** the session KPIs carry no AI cost value
- **THEN** the "AI cost" tile renders a neutral placeholder (an em dash), not `$0.00` or an error

#### Scenario: No tile for a rules-based portfolio

- **WHEN** a user opens the detail view of a rules-based portfolio
- **THEN** no "AI cost" tile SHALL be shown

### Requirement: Recommendation run model selection

The recommend (universe) and watchlist run-create forms SHALL let a user choose
the AI model for the run from the shared model catalog, defaulting the selection
to the configured default recommender model. The recommendation run detail/list
SHALL display the model each run used.

#### Scenario: Form offers a model selector defaulted to the configured model

- **WHEN** a user opens the recommend or watchlist run-create form
- **THEN** it SHALL present a model selector populated from the model catalog with
  the configured default recommender model pre-selected

#### Scenario: Selected model is submitted with the run

- **WHEN** a user picks a model and starts the run
- **THEN** the run SHALL be created with that model

#### Scenario: Run displays the model it used

- **WHEN** a user views a recommendation run in the list or detail view
- **THEN** the UI SHALL show the model that run used

### Requirement: Build completion communicates deferred allocation

Because a build no longer places opening trades, the AI portfolio build form SHALL
NOT imply that trades were placed when a build completes. On a successful build the
UI SHALL communicate that the portfolio was created and enrolled in daily
rebalancing and that it will be allocated on its next daily rebalance, so the user
understands the new portfolio starts empty (holding cash) rather than already
invested. The UI SHALL NOT present an "added N assets" or "opening trades placed"
style summary for the build result.

#### Scenario: Successful build communicates deferred allocation

- **WHEN** a user submits the build form and the build completes successfully
- **THEN** the UI SHALL communicate that the portfolio was created and enrolled and will be allocated on its next daily rebalance, and SHALL NOT state or imply that opening trades were placed

#### Scenario: No opening-trades summary on build completion

- **WHEN** a build completes successfully
- **THEN** the UI SHALL NOT render an "added N assets" or "opening trades placed" style summary for the build, because the build placed no trades

### Requirement: Session detail shows the rebalance cadence

The paper-trading session detail view SHALL display the session's rebalance cadence (daily, weekly, or monthly), defaulting to daily when none was recorded.

#### Scenario: Session shows its rebalance cadence

- **WHEN** a user opens a session's detail view
- **THEN** the UI SHALL display the session's rebalance cadence

#### Scenario: Cadence defaults to daily

- **WHEN** a user opens the detail view for a session with no recorded cadence
- **THEN** the UI SHALL show a daily cadence

### Requirement: Dashboard AI cost per portfolio panel

The dashboard SHALL render a panel that lists AI (LLM) cost **per portfolio and per bot
orchestrator**, showing one row per active portfolio and one row per active orchestrator
with its display label and all-time cumulative AI cost, plus a grand total row.
Orchestrator rows SHALL be visibly marked as orchestrators so they can be told apart from
portfolios.

The panel SHALL be positioned **above the market-performers tiles** (the Universe section's
best/worst performers) and SHALL NOT sit under the range-scoped performance section.

The panel SHALL cover active portfolios and active orchestrators only and SHALL be
independent of both the dashboard range selector and the combined-equity chart's portfolio
selection — it does not react to toggling portfolios in that chart.

Rows SHALL be ordered by cost descending so the most expensive portfolios and
orchestrators surface first. Monetary values SHALL use the app's USD currency formatting.

The panel SHALL reuse the per-session AI cost tile's degradation convention: a row whose
cost is unavailable SHALL show an em dash ("—") rather than `$0.00`, and when the cost
source is unavailable the panel SHALL show an explanatory hint ("Cost tracking
unavailable") instead of fabricated figures. A row with no recorded spend SHALL show
`$0.00`.

When there are no portfolios and no orchestrators, the panel SHALL show an empty state
rather than an empty table.

#### Scenario: Panel lists portfolios by cost with a total

- **WHEN** the dashboard loads and the AI cost breakdown is available
- **THEN** the panel shows one row per active portfolio with its label and cumulative AI
  cost, ordered by cost descending
- **AND** a total row summing the per-portfolio and per-orchestrator costs

#### Scenario: Panel appears above the market-performers tiles

- **WHEN** the dashboard renders
- **THEN** the AI cost panel is positioned above the market-performers (Universe best/worst)
  tiles and not within the range-scoped performance section

#### Scenario: Panel is independent of range and chart selection

- **WHEN** the operator changes the dashboard range or toggles portfolios in the combined
  equity chart
- **THEN** the AI cost panel's rows and figures do not change

#### Scenario: Unavailable cost degrades to an em dash with a hint

- **WHEN** the cost source is unconfigured or unavailable
- **THEN** affected costs render as "—" and the panel shows a "Cost tracking unavailable"
  hint rather than `$0.00` or an error

#### Scenario: Zero spend is distinct from unavailable

- **WHEN** a portfolio has a readable cost of zero
- **THEN** its row shows `$0.00`, not an em dash

#### Scenario: Empty state with no portfolios

- **WHEN** there are no active paper-trading portfolios and no active orchestrators
- **THEN** the panel shows an empty state instead of an empty table

#### Scenario: Orchestrator rows are marked and ordered with portfolios

- **WHEN** the breakdown includes an active orchestrator
- **THEN** its row is marked as an orchestrator, shows its label and all-time cost, and is
  ordered by cost together with the portfolio rows

### Requirement: AI build form hints when many signals are enabled

The AI build form SHALL show a **soft, non-blocking hint** when three or more of its opt-in
signal toggles (for example the technical-indicator trend, company-fundamentals,
news-sentiment, and price-ML toggles — whichever exist) are turned on at once, advising that
a focused set of complementary signals usually serves a strategy better than enabling every
signal (for example "Using many signals can dilute focus — 2–3 complementary signals usually
work best").

The hint SHALL be **advisory only**: it SHALL NOT disable the build action, SHALL NOT cap,
uncheck, or disable any toggle, and SHALL NOT change the request submitted to the backend.
When fewer than three opt-in signals are enabled, the hint SHALL NOT be shown. Toggling a
signal on or off SHALL update the hint's visibility live.

#### Scenario: Hint appears when three or more signals are enabled

- **WHEN** the operator has three or more of the AI build form's opt-in signal toggles turned
  on
- **THEN** the form SHALL display a soft advisory hint about focusing on a smaller set of
  complementary signals
- **AND** the build action SHALL remain enabled and the toggles SHALL remain exactly as the
  operator set them

#### Scenario: Hint is hidden below the threshold

- **WHEN** the operator has fewer than three opt-in signal toggles turned on
- **THEN** the form SHALL not display the hint

#### Scenario: Hint does not alter the submitted request

- **WHEN** the operator submits the build with three or more opt-in signals enabled despite
  the hint
- **THEN** the submitted request SHALL carry exactly the signals the operator enabled,
  unaffected by the hint

### Requirement: Dashboard broker account tile

The dashboard SHALL show a "Broker account" section containing a tile with the signed-in user's broker account's **free capital** — the capital still usable for new bots and AI portfolios. Free capital is the lower of:

- (a) the account's cash excluding short-sale proceeds, minus the cash Cadence has committed (the committed-cash check's difference);
- (b) the account's buying power, taken as the lower of its cash buying power and its margin buying power as reported by the broker. Cadence never borrows, and the broker rejects any buy beyond its buying power regardless of cash.

The tile SHALL also show the committed total, the account cash and the buying power it is measured against, in the app's USD formatting, and SHALL link to the Account page. The tile SHALL be account-wide: it SHALL NOT react to the dashboard range selector or to the combined-equity chart's portfolio selection. It SHALL refresh periodically like the rest of the live dashboard figures.

The tile SHALL warn:

- with an amber "low capital" warning when free capital is positive but below $1,000, the smallest capital a new bot or AI portfolio can be built with;
- with a red "no buying power" warning when that buying power (the lower of cash and margin buying power) is zero or negative, stating that the broker rejects every buy until margin is freed (for example by covering short positions);
- with a red "no capital left" warning when free capital is zero or negative while buying power remains, stating that new bots or portfolios cannot be funded;
- with a red "short positions" warning when the account holds one or more short positions, stating how many and their total value.

The short-positions warning SHALL be shown together with whichever capital warning applies. When none applies the tile SHALL show no warning. When the broker account cannot be read the tile SHALL say the broker is unavailable instead of showing figures or warnings.

#### Scenario: Healthy account

- **WHEN** free capital is $25,000 and the account holds no short positions
- **THEN** the tile SHALL show $25,000 of free capital, the committed total, account cash and buying power, and no warning

#### Scenario: Low capital

- **WHEN** free capital is $600
- **THEN** the tile SHALL show an amber low-capital warning

#### Scenario: No capital left

- **WHEN** free capital is zero or negative while the account still has buying power
- **THEN** the tile SHALL show a red warning that no capital is left for new bots or portfolios

#### Scenario: Buying power caps free capital

- **WHEN** Cadence's cash arithmetic leaves $25,000 free but the account's buying power is $8,000
- **THEN** the tile SHALL show $8,000 of free capital

#### Scenario: No buying power

- **WHEN** the account's buying power is $0 while short positions tie up its margin
- **THEN** the tile SHALL show $0 of free capital and a red "no buying power" warning together with the short-positions warning, and no "no capital left" warning

#### Scenario: Short positions

- **WHEN** the account holds two short positions worth $201,000 in total
- **THEN** the tile SHALL show a red warning naming two short positions and $201,000

#### Scenario: Broker unavailable

- **WHEN** the broker account cannot be read
- **THEN** the tile SHALL say the broker is unavailable and show no figures or warnings

#### Scenario: Independent of range and selection

- **WHEN** the operator changes the dashboard range or deselects portfolios in the equity chart
- **THEN** the tile's figures SHALL NOT change

#### Scenario: Margin buying power does not inflate free capital

- **WHEN** Cadence's arithmetic leaves $40,000 free, cash buying power is $30,000 and margin buying power is $325,000
- **THEN** the tile SHALL show $30,000 of free capital

#### Scenario: Non-admin user sees their own account

- **WHEN** a trader who is not an administrator opens the dashboard
- **THEN** the tile SHALL show the figures of that trader's own account and link to the Account page

### Requirement: Dashboard health section

The dashboard SHALL show a "Health" section, alongside the Broker account tile, that surfaces everything needing the user's attention without opening bot details or the Account page:

- **Bot ticks**:
  - the time of the latest tick and its processed / failed counts;
  - a red warning when ticks are stale (the market is open and no tick has run for more than 15 minutes);
  - a red warning when the latest tick itself failed, with its error;
  - a list of failing bots, each with its display name linking to the bot, its consecutive failure count and error message.
- **Rebalance failures**: a list of portfolios whose latest rebalance failed, each with its name linking to the portfolio, its model and the failure error.
- **Retired models**: a list of portfolios still on a retired model, each linking to the portfolio, with a "Migrate to…" action that lets the user pick a non-retired model and move all portfolios on that retired model in one step, then refreshes the dashboard.
- **Account consistency**: counts of orphan positions, shortfalls, short positions and unresolved orders from the user's own broker account overview, each non-zero count highlighted and the line linking to the Account page. When all are zero, it SHALL say the account matches Cadence's records. When the broker account cannot be read, this line SHALL say so.

When nothing needs attention the section SHALL state that all is healthy. The section SHALL be independent of the dashboard range and the equity-chart selection.

#### Scenario: All healthy

- **WHEN** ticks are current, no bot is failing, no rebalance failed, no portfolio uses a retired model and the account matches Cadence's records
- **THEN** the section SHALL show the latest tick and state that everything is healthy

#### Scenario: Stale ticks

- **WHEN** the overview reports ticks as stale
- **THEN** the section SHALL show a red warning that bot ticks have stopped running

#### Scenario: Failing bot is surfaced

- **WHEN** a bot has failed its last two ticks with a broker rejection
- **THEN** the section SHALL list it with a link to the bot, two consecutive failures and the rejection message

#### Scenario: Inconsistencies are counted

- **WHEN** the account has two short positions and one unresolved order
- **THEN** the section SHALL highlight two shorts and one unresolved order and link to the Account page

#### Scenario: Failed rebalance is surfaced

- **WHEN** a portfolio's latest rebalance failed because the provider rejected its model
- **THEN** the section SHALL list the portfolio with its model and that error, and SHALL NOT state that everything is healthy

#### Scenario: Retired-model portfolios can be migrated

- **WHEN** two portfolios use a retired model and the user picks a non-retired model under "Migrate to…" and confirms
- **THEN** the UI SHALL request the migration, refresh the dashboard, and no longer list those portfolios as retired

### Requirement: Switch a session's AI model from the detail view

For AI-managed sessions, the paper-trading session detail view SHALL show the session's AI model and let the user change it to any non-retired model in the catalog, with retired models shown as such and not selectable. On confirming, the UI SHALL request the change and refresh the session on success; while in flight the control SHALL indicate progress, and a failure SHALL surface an error leaving the displayed model unchanged. The control SHALL be unavailable for archived sessions and SHALL NOT be shown for rules-based portfolios.

#### Scenario: Change the model

- **WHEN** a user selects another model on a session on a retired model and confirms
- **THEN** the UI SHALL request the change and, on success, show the new model

#### Scenario: Retired models are not choosable

- **WHEN** a user opens the model control
- **THEN** retired catalog models SHALL be marked retired and SHALL NOT be selectable

#### Scenario: Failed change surfaces an error

- **WHEN** the change request fails
- **THEN** the UI SHALL surface an error and leave the displayed model unchanged

#### Scenario: No model control for a rules-based portfolio

- **WHEN** a user opens the detail view of a rules-based portfolio
- **THEN** neither a model nor a model control SHALL be shown

### Requirement: Bounded loading and actionable error states

Every view that loads data from the API SHALL end its loading state within a bounded time: API requests SHALL time out, and a failed or timed-out request SHALL be retried at most once before the view shows an error state. The error state SHALL distinguish an unreachable or timed-out service from a server error and from an authorisation failure, SHALL give a short plain-language explanation, and SHALL offer a Retry control that re-requests the data. Client errors (4xx) SHALL NOT be retried automatically. The dashboard SHALL additionally show a banner "Broker unreachable — showing last known values" whenever the overview reports the broker as unreachable, while still rendering the available figures.

#### Scenario: Timeout ends the spinner

- **WHEN** the dashboard overview request does not complete within the request timeout
- **THEN** the dashboard SHALL replace the loading indicator with an error state that says the request timed out, with a Retry control

#### Scenario: Server error is explained

- **WHEN** a view's request fails with a server error
- **THEN** the view SHALL show an error state stating the service reported an error, with a Retry control

#### Scenario: Retry re-requests

- **WHEN** the user presses Retry on an error state
- **THEN** the view SHALL re-request the data and show the loading state until it resolves or fails again

#### Scenario: Broker outage banner

- **WHEN** the overview reports `broker_reachable` false
- **THEN** the dashboard SHALL show the "Broker unreachable — showing last known values" banner above the figures

### Requirement: Admin recommender model card

The Admin page SHALL include a "Recommender model" card, visible only to administrators, that shows the effective recommender model by display name together with its source (admin setting or environment default), and lets the administrator choose a different model from a select of the non-retired catalog models and save it. While saving, the control SHALL show progress; on failure it SHALL show an error and keep the previous value. When the effective recommender model is retired the card SHALL show a prominent warning explaining that recommendation runs without a chosen model, the universe evaluation and bot summaries will fail until a different model is saved.

#### Scenario: Card shows the effective model and source

- **WHEN** an administrator opens the Admin page
- **THEN** the card SHALL show the effective model's name and whether it comes from the admin setting or the environment

#### Scenario: Save a new model

- **WHEN** the administrator selects a non-retired model and saves
- **THEN** the app SHALL send the change, show the new model as effective with source admin setting, and refresh the Health data

#### Scenario: Retired models are not selectable

- **WHEN** the select is opened
- **THEN** it SHALL NOT offer retired models

#### Scenario: Retired effective model warns

- **WHEN** the effective recommender model is retired
- **THEN** the card SHALL show the warning

#### Scenario: Non-admin does not see the card

- **WHEN** a non-administrator uses the app
- **THEN** the Admin page and its recommender-model card SHALL NOT be available to them

### Requirement: Health warnings for the recommender model and retired orchestrators

For an administrator, the Dashboard Health section SHALL show a warning when the effective recommender model is retired, naming the model and linking to the Admin recommender-model card, and Health SHALL NOT read "All healthy" while it is outstanding. The Health retired-model list SHALL include orchestrators, labelled as orchestrators, and the existing "Migrate to…" action for a retired model SHALL move both the portfolios and the orchestrators on it.

#### Scenario: Retired recommender model warned to admin

- **WHEN** an administrator views Health while the effective recommender model is retired
- **THEN** a warning naming the model SHALL appear with a link to the Admin card, and Health SHALL NOT state "All healthy"

#### Scenario: Orchestrator listed and migrated

- **WHEN** an orchestrator runs on a retired model and the user migrates that model to another
- **THEN** the orchestrator SHALL be listed before and no longer listed after the migration

### Requirement: Switch an orchestrator's AI model from its detail view

The orchestrator detail view SHALL show the orchestrator's model and, for a user who may act on it and while it is not archived, let them choose a different non-retired model and apply it. Retired models SHALL NOT be selectable (the current model stays shown, labelled retired, if it is one). The view SHALL show progress while applying and an error if the change fails, and SHALL be read-only for archived orchestrators and for users who may not act on it.

#### Scenario: Change the model

- **WHEN** the owner selects a different non-retired model and confirms
- **THEN** the app SHALL send the change and show the new model

#### Scenario: Read-only when not allowed

- **WHEN** the orchestrator is archived or the viewer may not act on it
- **THEN** the model SHALL be shown without a selector

#### Scenario: Failure shown

- **WHEN** the change is rejected
- **THEN** an error SHALL be shown and the previous model kept

### Requirement: Account navigation entry and page

The application shell SHALL provide an "Account" navigation entry for every signed-in user, placed directly after the "System" entry, leading to an Account page about the user's own brokerage account. The entry SHALL indicate when it is the active view, like the other navigation entries. The System page SHALL remain unchanged.

The Account page SHALL show the broker account overview:

- account cash, cash buying power, margin buying power and total value;
- the committed-cash check, with its itemised contributors, committed total, account cash (excluding short-sale proceeds, with the excluded amount shown) and difference, visibly warning on a shortfall;
- the open orders;
- the unresolved orders, with a "Reconcile now" action that shows the reconciliation result;
- the positions comparison, with each row's broker quantity, Cadence quantity, classification and orphan quantity;
- an orders log.

The page SHALL offer a manual refresh. When the broker is unavailable, the page SHALL say so instead of showing figures.

Each orphan, shortfall or short row SHALL show its likely source and any open assignment. It SHALL offer a "Details" control that opens the row's full attribution (the evidence items with their time, owner, description and effect, and the likely source) and the symbol's assignment history. When the user has the trader role, it SHALL also offer an "Assign" control. This control lets the user pick one of their own portfolios or bots, or "outside Cadence", and enter an optional note; once confirmed, the row SHALL show the assignment. An open assignment SHALL offer "Clear".

The orders log SHALL list the account's journaled orders, paginated with Prev/Next and "Page X of N". Each entry SHALL show its owner (linking to the portfolio or bot), symbol, side, requested, filled and booked quantity, fill price, broker status, state and fill-drift flag. The log SHALL offer filters for owner, symbol, state and fill drift only.

Fix actions:

- **Flatten.** Each flattenable orphan row SHALL offer a "Flatten" action. The page SHALL offer a "Flatten all orphans" action when at least one row is flattenable.
- **Restore.** Each shortfall or short row without a pending order SHALL offer a "Restore" action showing the quantity that would be bought. The page SHALL offer a "Restore all" action when at least one row is restorable.
- **Write off.** Each crypto row eligible for a fee write-off SHALL offer a "Write off" action showing the quantity that would be removed from Cadence's records. The page SHALL offer "Write off all" when at least one row is eligible.

Each Flatten and Restore action SHALL first open a confirmation dialog naming the symbols and quantities that will be sold or bought, and noting that the final quantities are recomputed at execution. Each Write off action SHALL first open a confirmation dialog stating that Cadence's records are lowered to the account's holding and no order is sent. Nothing SHALL be sold, bought or written off unless the user confirms.

The fix, reconcile and assign actions SHALL be offered only to users with the trader role. After an action completes, the page SHALL show the per-symbol outcome and refresh the overview. Rows that are neither flattenable nor restorable SHALL show why (matched or pending order) and offer no fix action.

#### Scenario: Account entry follows System

- **WHEN** a signed-in user views the sidebar navigation
- **THEN** it SHALL show an "Account" entry directly after the "System" entry

#### Scenario: Account page shows the account and cash check

- **WHEN** the user opens the Account page and the broker is reachable
- **THEN** the page SHALL show the account's cash, buying power and total value, the cash check with its contributors and difference, the open orders, and the positions comparison

#### Scenario: Shortfall is highlighted

- **WHEN** the cash check reports a shortfall
- **THEN** the page SHALL visibly warn that Cadence has committed more cash than the account holds

#### Scenario: Flatten requires confirmation

- **WHEN** the user selects "Flatten" on an orphan row
- **THEN** the page SHALL show a confirmation dialog naming the symbol and orphan quantity, and SHALL submit nothing if the user cancels

#### Scenario: Outcome is shown after flattening

- **WHEN** the user confirms a flatten action
- **THEN** the page SHALL show each symbol's outcome (sold, skipped or failed with its reason) and refresh the overview

#### Scenario: Non-flattenable rows explain themselves

- **WHEN** a row is matched, a shortfall, short, or has a pending order
- **THEN** it SHALL show that status and offer no flatten action

#### Scenario: Broker unavailable on the Account page

- **WHEN** the broker cannot be reached
- **THEN** the Account page SHALL say the broker is unavailable and show no figures or actions

#### Scenario: Restore requires confirmation

- **WHEN** the user selects "Restore" on a short or shortfall row
- **THEN** the page SHALL show a confirmation dialog naming the symbol and the quantity to buy, and SHALL submit nothing if the user cancels

#### Scenario: Unresolved orders and reconcile now

- **WHEN** the overview lists unresolved orders and the user selects "Reconcile now"
- **THEN** the page SHALL run reconciliation, show the booked, closed-out and remaining counts, and refresh the overview

#### Scenario: Write off requires confirmation

- **WHEN** the user selects "Write off" on an eligible crypto row
- **THEN** the page SHALL show a confirmation naming the coin and quantity, stating that no order is sent, and SHALL change nothing if the user cancels

#### Scenario: Attribution details

- **WHEN** the user opens "Details" on a shortfall row
- **THEN** the page SHALL load and show the row's evidence items with their effects, the likely source and the assignment history

#### Scenario: Assign a discrepancy

- **WHEN** a trader selects "Assign" on an orphan row, picks one of their bots, enters a note and confirms
- **THEN** the page SHALL record the assignment and show the bot and note on the row

#### Scenario: Viewer sees no actions

- **WHEN** a user with only the viewer role opens the Account page
- **THEN** the page SHALL show the overview, attribution and orders log, and SHALL offer no Flatten, Restore, Write off, Reconcile now or Assign action

#### Scenario: Orders log filter

- **WHEN** the user filters the orders log for fill drift
- **THEN** only orders flagged with fill drift SHALL be listed

### Requirement: Admin page holds platform settings

The application shell SHALL keep an "Admin" navigation entry, visible to administrators only, placed directly after the "Account" entry. It SHALL lead to an Admin page that holds platform-wide settings only: the recommender model card and the platform credentials. The Admin page SHALL NOT show any brokerage account figures, positions, orders or account actions; those live on the Account page.

#### Scenario: Admin entry follows Account

- **WHEN** an administrator views the sidebar navigation
- **THEN** it SHALL show an "Admin" entry directly after the "Account" entry

#### Scenario: Admin page has no account section

- **WHEN** an administrator opens the Admin page
- **THEN** it SHALL show the platform settings and no broker account overview or account actions

### Requirement: Orders panel on portfolio and bot detail

The AI portfolio detail page and the strategy bot detail page SHALL each show an "Orders" panel listing that portfolio's or bot's journaled orders, newest first. The list SHALL be paginated with Prev/Next and "Page X of N". Each entry SHALL show:

- the submission time (in the viewer's local time), symbol, side and purpose;
- the requested, filled and booked quantity, and the fill price;
- the broker status and the state (pending, booked or closed out).

Entries with fill drift SHALL be visibly flagged, with the difference stated in text and not by colour alone. With no orders, the panel SHALL say so. The panel SHALL be read-only.

#### Scenario: Bot detail shows its orders

- **WHEN** a user opens a bot that has sent orders
- **THEN** the Orders panel SHALL list them with quantities, price, status and state

#### Scenario: Drift is flagged

- **WHEN** a portfolio order was booked as 10 but filled 6
- **THEN** its entry SHALL be flagged and state the 4-share difference

#### Scenario: Paging

- **WHEN** a portfolio has 45 orders and the user selects Next
- **THEN** the panel SHALL show the next page and "Page 2 of 3"

#### Scenario: No orders

- **WHEN** a new portfolio has sent no orders
- **THEN** the panel SHALL say there are no orders yet

### Requirement: AI build form savings plan section

The AI portfolio build form SHALL offer an optional "Savings plan" section, off by default. When the user enables it, the form SHALL show:

- an amount in USD;
- a frequency choice of Weekly or Monthly;
- a weekday picker for Weekly (Monday to Sunday), or a day-of-month picker for Monthly (1 to 28).

The section SHALL explain that each payment is added as cash and invested at the portfolio's next scheduled rebalance. The form SHALL NOT submit while an enabled plan is invalid: an amount below $1.00, or a missing day. When the section is enabled, the build request SHALL carry the plan. When it is disabled, the build request SHALL carry no plan.

#### Scenario: Plan off by default

- **WHEN** the user opens the AI build form
- **THEN** the savings plan section SHALL be disabled and a build SHALL carry no plan

#### Scenario: Build with a monthly plan

- **WHEN** the user enables the section, enters $50, picks Monthly and day 1, and builds
- **THEN** the build request SHALL carry a $50 monthly plan on day 1

#### Scenario: Picker follows the frequency

- **WHEN** the user switches the frequency from Monthly to Weekly
- **THEN** the form SHALL show the weekday picker instead of the day-of-month picker

#### Scenario: Invalid amount blocks submit

- **WHEN** the section is enabled with an amount of $0
- **THEN** the build action SHALL be disabled

### Requirement: Savings plan card on the portfolio detail page

The AI portfolio detail page SHALL show a "Savings plan" card. When the portfolio has a plan, the card SHALL show:

- its amount;
- its schedule in words (for example "$50 monthly on day 1" or "$25 weekly on Friday");
- whether it is active or paused;
- its next payment date;
- the most recent payments, each with date, amount and outcome. Skipped payments SHALL be shown with their reason, stated in text and not by colour alone.

The card SHALL state that payments are invested at the next scheduled rebalance.

For users with the trader role, the card SHALL offer these actions:

- with a plan: "Edit" (the same fields as the build form), "Pause" or "Resume", and "Remove". "Remove" SHALL first ask for confirmation and state that past payments are kept.
- without a plan: "Set up savings plan".

The card SHALL refresh the plan, the payment list and the portfolio's figures after each action. Viewers SHALL see the card read-only. For a stopped or archived portfolio, the card SHALL show any plan read-only, state that no further payments will be made, and offer no "Set up" action.

#### Scenario: Plan details shown

- **WHEN** a user opens a portfolio with an active $50 monthly plan on day 1, next payment 2027-03-01
- **THEN** the card SHALL show "$50 monthly on day 1", Active, and 2027-03-01 as the next payment

#### Scenario: Skipped payment visible

- **WHEN** the plan's latest payment was skipped for insufficient capital
- **THEN** the card SHALL list it as skipped with the reason in text

#### Scenario: Set up from the detail page

- **WHEN** a trader opens a running portfolio without a plan, selects "Set up savings plan", enters $25 weekly on Friday and saves
- **THEN** the card SHALL show the new active plan with its next payment date

#### Scenario: Pause and resume

- **WHEN** a trader pauses an active plan
- **THEN** the card SHALL show it as paused and offer "Resume"

#### Scenario: Remove requires confirmation

- **WHEN** a trader selects "Remove"
- **THEN** a confirmation SHALL state that past payments are kept, and nothing SHALL be removed if the trader cancels

#### Scenario: Viewer sees no actions

- **WHEN** a viewer opens a portfolio with a plan
- **THEN** the card SHALL show the plan and its payments with no Set up, Edit, Pause, Resume or Remove action

### Requirement: AI build form hides the asset-class cap for a single-class scope

While the AI portfolio build form's asset scope is stocks only or crypto only, the form SHALL NOT show the **maximum percentage per asset class** guardrail control, SHALL NOT validate it, and SHALL send no per-class cap with the build request, even when the guardrails are enabled. While the scope is both, the control SHALL be shown, validated, and sent as before. Switching the scope back to both SHALL show the control again with its previous (or default) value.

#### Scenario: Stocks-only scope hides the class cap

- **WHEN** a user selects the stocks-only scope and enables the risk guardrails in the build form
- **THEN** the form SHALL NOT show the maximum-per-asset-class control, and submitting SHALL send no per-class cap while sending the other guardrail parameters

#### Scenario: Both scope shows the class cap

- **WHEN** a user selects the both scope and enables the risk guardrails in the build form
- **THEN** the form SHALL show the maximum-per-asset-class control and send its value with the build request

### Requirement: Session detail marks the asset-class cap as not applicable

When a session's risk guardrails are enabled, the session detail view SHALL show the maximum percentage per asset class as **not applicable** whenever the session's current asset scope is stocks only or crypto only, whatever value the session has persisted, because that cap is not enforced for a single-class scope. When the scope is both, the view SHALL show the persisted cap, or that no per-class cap is set when none is persisted.

#### Scenario: Stocks-only session shows the class cap as not applicable

- **WHEN** a user opens the detail view of a stocks-only session with guardrails enabled and a persisted maximum per asset class of 60%
- **THEN** the view SHALL show the maximum per asset class as not applicable rather than 60%

#### Scenario: Two-class session shows its class cap

- **WHEN** a user opens the detail view of a session whose scope is both, with guardrails enabled and a maximum per asset class of 60%
- **THEN** the view SHALL show the maximum per asset class as 60%

### Requirement: AI build form offers churn control

The AI portfolio build form SHALL offer a "Reduce churn" checkbox, ticked by default. While it is ticked, the form SHALL show three editable fields, pre-filled with their defaults:
- minimum trade size in dollars (100);
- drift band in percentage points (2);
- minimum holding period in days (5).

The form SHALL explain that 0 turns that rule off. It SHALL block submission while a value is outside its allowed range. It SHALL send the drift band as a fraction, so 2 points becomes 0.02. When the checkbox is unticked, the form SHALL hide the fields and send churn control as off.

#### Scenario: Default build is opted in

- **WHEN** a user opens the build form and submits without touching churn control
- **THEN** the request SHALL enable churn control with a minimum trade size of 100, a drift band of 0.02 and a minimum holding period of 5

#### Scenario: Opting out

- **WHEN** a user unticks "Reduce churn"
- **THEN** the three fields SHALL be hidden and the request SHALL send churn control as off

#### Scenario: Invalid value blocks submit

- **WHEN** a user enters a drift band of 60 points
- **THEN** the form SHALL show the field as invalid and SHALL NOT submit

### Requirement: Show and edit churn control from the session detail view

The session detail view SHALL show the session's churn-control setting: "Off", or the three values (minimum trade, drift band in points, minimum holding period in days), with a rule set to 0 shown as off. A user who may act on the session SHALL be able to open an editor from there. The editor SHALL let them switch churn control on or off and change the three values, using the same validation as the build form. Saving SHALL send the change, show in-flight and error states, and refresh the displayed setting on success. The view SHALL state that changes apply from the next rebalance. A user who may not act on the session SHALL see the setting without the editor.

#### Scenario: Enable on an existing session

- **WHEN** a user who may act on an opted-out session opens the editor, turns churn control on and saves
- **THEN** the change SHALL be sent and the detail view SHALL show the new values

#### Scenario: Read-only viewer

- **WHEN** a user who may not act on the session views it
- **THEN** the churn-control setting SHALL be shown and no editor SHALL be offered

#### Scenario: Save fails

- **WHEN** saving the churn-control change fails
- **THEN** the editor SHALL show an error and the displayed setting SHALL stay unchanged

### Requirement: Run detail shows orders held by churn control

The AI run detail view SHALL show a "Held by churn control" card when the run held back orders. The card SHALL list each held order's ticker, side, notional and rule in plain words (minimum holding period, drift band, minimum trade size, cash cap). It SHALL be kept separate from the "Skipped / not executed" orders. The card SHALL NOT be shown when the run held nothing back.

#### Scenario: Holds listed

- **WHEN** a user opens a rebalance run that held back a drift-band trim of AAPL
- **THEN** the "Held by churn control" card SHALL list AAPL with its side, notional and "Drift band"

#### Scenario: No holds

- **WHEN** a user opens a run with no held-back orders
- **THEN** no "Held by churn control" card SHALL be shown

### Requirement: Close portfolio control respects market hours

On an AI portfolio's detail page, the "Close portfolio" control SHALL be disabled when the session's close readiness reports that a close is not currently allowed, that is, when the equity market is closed and the portfolio holds equities. While disabled, it SHALL show a hint explaining why: "Market closed — this portfolio holds stocks; close it during market hours".

The control SHALL stay enabled in these cases, because the server still enforces the rule:
- while the readiness read is loading;
- when the readiness read fails.

The readiness SHALL be refreshed periodically while the page is open, so the control re-enables once the market opens without a manual reload.

When a close request is refused with a conflict, the page SHALL show the server's message rather than a generic one.

The close request SHALL use its own client timeout, long enough to cover the server's worst-case close. That worst case includes the server's wait for sell fills, so the page never reports a close as failed while the server is still completing it. Every other request SHALL keep the application's shared default timeout.

#### Scenario: Close disabled outside market hours for an equity portfolio

- **WHEN** the user opens the detail page of an active AI portfolio that holds equities while the equity market is closed
- **THEN** the "Close portfolio" control SHALL be disabled and the market-closed hint SHALL be shown

#### Scenario: Close enabled for a crypto-only portfolio outside market hours

- **WHEN** the user opens the detail page of an active AI portfolio that holds only crypto while the equity market is closed
- **THEN** the "Close portfolio" control SHALL be enabled and no market-closed hint SHALL be shown

#### Scenario: Close enabled while readiness is unknown

- **WHEN** the close-readiness read is still loading or has failed
- **THEN** the "Close portfolio" control SHALL remain enabled for an active portfolio

#### Scenario: Server refusal is shown readably

- **WHEN** a close request is refused with a conflict carrying a message
- **THEN** the page SHALL display that message

#### Scenario: Close request outlasts the shared timeout

- **WHEN** the user confirms a close
- **THEN** the request SHALL use the close-specific timeout, which exceeds the server's sell-fill wait, rather than the shared default

### Requirement: Dashboard portfolio behaviour section

The Dashboard SHALL render a "Portfolio behaviour" section directly after the range-scoped Performance section, showing how much the user's active AI portfolios overlap in their current holdings. It SHALL be marked as reflecting current holdings, and SHALL NOT react to the dashboard range selector or to the combined-equity chart's portfolio selection.

The section SHALL show:

- A **portfolio overlap** list with one row per pair of portfolios, in the order the system returns them (highest overlap first), each row naming both portfolios (each linking to that portfolio's page), the overlap as a percentage, and the number of shared names with the shared tickers visible.
- A **most commonly held** list with one row per ticker, showing the ticker, how many portfolios hold it, and the combined market value in the app's USD formatting.

When fewer than two AI portfolios hold positions, the section SHALL show an empty-state message explaining that overlap needs at least two portfolios with positions, instead of the lists. While the data is loading or unavailable, the section SHALL NOT block or hide the rest of the dashboard. The data SHALL refresh periodically but less often than the range-scoped overview.

#### Scenario: Pairs and common names render

- **WHEN** the Dashboard loads and three AI portfolios hold positions
- **THEN** the Portfolio behaviour section SHALL list the three portfolio pairs with their overlap percentages and shared names, and the tickers held by at least two of them with holder counts and combined values

#### Scenario: Portfolio names link to their pages

- **WHEN** the user selects a portfolio name in the overlap list
- **THEN** the app SHALL navigate to that portfolio's page

#### Scenario: Empty state with fewer than two invested portfolios

- **WHEN** the user has at most one AI portfolio with positions
- **THEN** the section SHALL show the empty-state message instead of the lists

#### Scenario: Independent of the range selector

- **WHEN** the user changes the dashboard range
- **THEN** the Portfolio behaviour section SHALL keep showing the same current-holdings figures and SHALL carry its current-holdings marking rather than a range indication

#### Scenario: Failure does not break the dashboard

- **WHEN** the holdings-overlap request fails
- **THEN** the rest of the dashboard SHALL still render

### Requirement: Account rows awaiting booking

On the Account page, a positions row marked as awaiting booking SHALL be labelled "awaiting booking — run Reconcile now". It SHALL offer no Flatten, Restore or Write off action, and it SHALL be left out of the "Flatten all orphans", "Restore all" and "Write off all" actions and their confirmation dialogs.

#### Scenario: Unbooked row explains itself

- **WHEN** a shortfall row is marked awaiting booking
- **THEN** the row SHALL show "awaiting booking — run Reconcile now"
- **AND** it SHALL offer no Restore action

#### Scenario: Bulk restore excludes rows awaiting booking

- **WHEN** the only shortfall rows are marked awaiting booking
- **THEN** the page SHALL NOT offer "Restore all"

### Requirement: Backtests navigation entry

The application shell SHALL show a "Backtests" navigation entry directly after "Orchestrators" only
when the environment status reports backtests as enabled. While the status is unknown or backtests
are disabled, the entry SHALL be hidden and the backtest addresses SHALL show the not-available
message instead of a backtest view.

#### Scenario: Enabled

- **WHEN** a user opens the application in a deployment with backtests enabled
- **THEN** the sidebar SHALL show "Backtests" directly after "Orchestrators"

#### Scenario: Disabled

- **WHEN** a user opens the application in a deployment with backtests disabled
- **THEN** the sidebar SHALL NOT show "Backtests"

#### Scenario: Direct address while disabled

- **WHEN** a user opens a backtest address in a deployment with backtests disabled
- **THEN** the shell SHALL say that backtests are not available here

### Requirement: Backtest list and start form

The Backtests view SHALL list the user's runs with start time, status, period, bar sizes, number of
stocks and presets, and the best combination of the selection period with its test result. It SHALL offer a form to start
a run with sensible defaults, and actions to cancel or delete a run. Deleting SHALL ask for
confirmation. Progress SHALL update without a reload.

#### Scenario: Start a run

- **WHEN** a user submits the form
- **THEN** the new run SHALL appear in the list and show its progress

#### Scenario: Rejected run

- **WHEN** the system rejects the run's settings
- **THEN** the form SHALL show the reason and keep the entries

### Requirement: Backtest comparison view

A run's view SHALL show its settings, the limits of the results, and a table of all combinations
ranked by the selection period, with selection and test figures and the buy-and-hold comparison
side by side. The table SHALL be filterable by bar size. The view SHALL offer the report download
once the run has succeeded.

#### Scenario: Compare bar sizes

- **WHEN** a user opens a run with one preset on three bar sizes
- **THEN** the table SHALL show three rows with their selection and test returns

#### Scenario: Download the report

- **WHEN** a user selects "Download report" on a succeeded run
- **THEN** the browser SHALL save the run's ZIP file

### Requirement: Backtest result view

Selecting a combination SHALL open its result with the figures of both periods, a chart of its daily
value against both buy-and-hold lines with the two periods marked, a summary per stock, and the
trades with entry, exit, reason and result.

#### Scenario: Drill down to trades

- **WHEN** a user selects a combination and then one of its stocks
- **THEN** the view SHALL show that stock's trades with exit reason and result

### Requirement: Portfolio backtest start form

The Backtests page SHALL let the user choose between a bot backtest and a portfolio backtest before
starting one. The portfolio form SHALL offer the universe (by default the S&P 500), the period, capital,
costs and price feed with their default values and SHALL describe the rules and the four fixed variants.
The run list SHALL show each run's type and, for a portfolio backtest, its universe.

#### Scenario: Start with defaults

- **WHEN** a user chooses the portfolio backtest and submits without changes
- **THEN** the UI SHALL start the run and show it in the list as a portfolio backtest

#### Scenario: Rejected run

- **WHEN** the system rejects the run
- **THEN** the form SHALL show the reason and keep the entries

#### Scenario: Universe too small

- **WHEN** a universe has fewer than 30 eligible stocks
- **THEN** the form SHALL disable it and say why

### Requirement: Portfolio backtest result page

The page of a portfolio backtest SHALL show progress while it runs. After success it SHALL show the
decision checks, the effect of the indicators, a table with the figures of the variants and
comparisons, the returns per calendar year, a chart of their values over time, the limits of the results and the report download.

#### Scenario: Checks at a glance

- **WHEN** a user opens a succeeded portfolio backtest
- **THEN** each decision check SHALL be shown as passed or not passed in words, with its figures

#### Scenario: Failed run

- **WHEN** a user opens a failed portfolio backtest
- **THEN** the page SHALL show the reason and no result

### Requirement: Choosing who manages a new portfolio

While the deployment offers rules-based portfolios, the "New portfolio" control on the Portfolios page
SHALL open a dialog that first asks whether AI or technical rules manage the portfolio, with AI
preselected. It SHALL explain both in one or two sentences and SHALL state that the choice cannot be
changed later. It SHALL NOT mark technical rules as an experiment or show a warning about them.
Otherwise the dialog SHALL show the AI build form without a choice.

#### Scenario: Default choice

- **WHEN** a user opens the dialog
- **THEN** AI SHALL be selected and the existing AI build form SHALL be shown

#### Scenario: Choosing technical rules

- **WHEN** a user chooses technical rules
- **THEN** the form for a rules-based portfolio SHALL be shown without a warning

#### Scenario: Not offered

- **WHEN** the deployment does not offer rules-based portfolios and a user opens the dialog
- **THEN** the AI build form SHALL be shown and technical rules SHALL NOT be mentioned

### Requirement: Rules-based portfolio form

The form for a rules-based portfolio SHALL let the user choose between the rules with indicators
(preselected) and without, and SHALL explain the difference and state that it cannot be changed later.
It SHALL let the user choose daily, weekly or monthly (preselected) rebalancing, SHALL say when each
schedule trades, and SHALL state that the schedule cannot be changed later.
Besides this it SHALL offer only the capital, the benchmark, the stop-loss,
churn control, the savings plan and including watchlist assets (off), with the same defaults as the AI build form, except that the minimum
holding period SHALL be 0 days. It SHALL state that
the portfolio holds stocks only. It SHALL say that the stop-loss was not part of
the backtest.

#### Scenario: Reading the rules

- **WHEN** a user opens the form
- **THEN** it SHALL state in plain words when the chosen rule version buys, keeps and sells a stock and when money stays in cash

#### Scenario: Choosing the rules without indicators

- **WHEN** a user chooses the rules without indicators and submits the form
- **THEN** the UI SHALL request a portfolio with that rule version

#### Scenario: Choosing a schedule

- **WHEN** a user chooses daily rebalancing and submits the form
- **THEN** the UI SHALL request a rules-based portfolio with daily rebalancing, and its detail view SHALL show "Daily" as the rebalance cadence

#### Scenario: Build with defaults

- **WHEN** a user submits the form without changes
- **THEN** the UI SHALL request a rules-based portfolio with indicators, monthly rebalancing, 10,000 USD, the S&P 500 benchmark, no stop-loss, no watchlist assets, and churn control on with a minimum holding period of 0 days

#### Scenario: Capital below the minimum

- **WHEN** a user enters less than 5,000 USD
- **THEN** the form SHALL name the minimum and SHALL NOT submit

#### Scenario: Including watchlist assets

- **WHEN** a user enables "Include watchlist assets" and submits the form
- **THEN** the UI SHALL request a portfolio that includes them, and the form SHALL have said which watchlist stocks count and that the choice cannot be changed later

### Requirement: Rules-based portfolios in lists and details

Portfolio lists and the detail view SHALL state whether AI, rules with indicators or rules without
indicators manage a portfolio. For
a rules-based portfolio the detail view SHALL hide everything that only concerns AI: signals, risk
profile, learning feedback and prompt version. It SHALL show whether the portfolio includes watchlist assets. Its run page SHALL show the ranking and the reason for each
decision in place of the AI's reasoning.

#### Scenario: Telling portfolios apart

- **WHEN** a user has one portfolio of each rule version and one AI portfolio and opens the list
- **THEN** each SHALL be labelled with what manages it

#### Scenario: Reading a run

- **WHEN** a user opens a completed rebalance of a rules-based portfolio
- **THEN** each stock bought, kept or sold SHALL be shown with its rank, its indicators and the reason

#### Scenario: Watchlist option on the detail view

- **WHEN** a user opens a rules-based portfolio that includes watchlist assets
- **THEN** the detail view SHALL show the option as on

### Requirement: Schedule comparison on the portfolio backtest page

The page of a succeeded portfolio backtest SHALL show the schedule comparison as a table with one row
per version and schedule, together with its note. The other tables and the chart SHALL keep showing
the monthly variants and comparisons only.

#### Scenario: Comparing schedules

- **WHEN** a user opens a succeeded portfolio backtest
- **THEN** monthly, weekly and daily SHALL be listed below each other for the version with indicators
  and for the one without

#### Scenario: Older run

- **WHEN** a user opens a run without weekly and daily simulations
- **THEN** the page SHALL show no schedule comparison and SHALL otherwise be unchanged

### Requirement: Schedules in the portfolio backtest form

The portfolio start form SHALL say that the rules are tested monthly and that weekly and daily
rebalancing are simulated for comparison. It SHALL NOT offer a schedule to choose.

#### Scenario: Reading the form

- **WHEN** a user opens the portfolio backtest form
- **THEN** it SHALL name all three schedules and SHALL contain no field for them

### Requirement: Weekly update on the Watchlist page

The Watchlist page SHALL show the target size in percent and as a number of stocks, the current size, and
the last update with its date, the number of added and of removed stocks, or its error, and a link to the
update's detail view. An administrator SHALL be able to set, change and turn off the target there; other
users SHALL only see it. Before a target is saved, the page SHALL say that portfolios sell removed stocks
right away. A stock being removed SHALL be marked in the table.

#### Scenario: Administrator enters a target

- **WHEN** an administrator enters 10% with 135 assets in the S&P 500 universe
- **THEN** the page SHALL show that this means 14 stocks, 10% of the S&P 500 universe, and that portfolios
  sell removed stocks right away

#### Scenario: Other user

- **WHEN** a user without the admin role opens the page
- **THEN** the page SHALL show the target and the last update without a way to change the target

#### Scenario: No target

- **WHEN** no target is set
- **THEN** the page SHALL say that the weekly update is off

#### Scenario: Failed update

- **WHEN** the last update failed
- **THEN** the page SHALL show that it failed and why

#### Scenario: Last update changed stocks

- **WHEN** the last update added 2 stocks and removed 1
- **THEN** the page SHALL show both numbers and link to the detail view with the stocks and reasons

### Requirement: Watchlist removals on the portfolio page

The portfolio detail page SHALL label a trade and a run caused by the removal of a watchlist stock as
"Watchlist removal", distinct from rebalances and stop-losses.

#### Scenario: Sale after a removal

- **WHEN** a user views a portfolio that sold a stock removed from the watchlist
- **THEN** the trade and the run SHALL be labelled "Watchlist removal"

### Requirement: Watchlist updates in the Runs view

The Runs view SHALL list the weekly watchlist updates among the other runs, sorted by time, each with its
type, status, number of added and removed stocks, and duration. A "Watchlist" filter SHALL show only the
updates. They belong to no user or portfolio, so every signed-in user SHALL see them, whatever the choice
of users, with an empty session and owner.

#### Scenario: All runs

- **WHEN** a user opens the Runs view after a rebalance on Monday and a watchlist update on Tuesday
- **THEN** the update SHALL be listed above the rebalance, and the total SHALL count both

#### Scenario: Only watchlist updates

- **WHEN** a user selects the "Watchlist" filter
- **THEN** only watchlist updates SHALL be listed

#### Scenario: Another filter

- **WHEN** a user selects the "Rebalances" filter
- **THEN** no watchlist update SHALL be listed

### Requirement: Detail view of a watchlist update

A user SHALL be able to open a watchlist update from the Runs view. The detail view SHALL show its time,
status, duration, target size, and the added and the removed stocks with a reason each. For a failed update
it SHALL show the error.

#### Scenario: Stocks changed

- **WHEN** a user opens an update that added 2 stocks and removed 1
- **THEN** the view SHALL show all three with their reasons

#### Scenario: No change

- **WHEN** a user opens a successful update without changes
- **THEN** the view SHALL say that no stock was added or removed

#### Scenario: Failed update

- **WHEN** a user opens a failed update
- **THEN** the view SHALL show that it failed and why

#### Scenario: Unknown update

- **WHEN** a user opens the address of an update that does not exist
- **THEN** the view SHALL say that it could not be loaded and link to the runs

### Requirement: Watchlist tiles next to each other

On wide screens the Watchlist page SHALL show the "Weekly update" and the "Discover emerging companies"
tiles next to each other, and on narrow screens below each other.

#### Scenario: Wide screen

- **WHEN** a user opens the Watchlist page on a desktop screen
- **THEN** both tiles SHALL be in one row above the table

#### Scenario: Phone

- **WHEN** a user opens the Watchlist page on a phone
- **THEN** the tiles SHALL be below each other without horizontal scrolling

### Requirement: Discovery is disabled while a target size is set

While a target size is set, the "Discover emerging companies" tile SHALL stay visible, SHALL NOT accept
input or start a run, and SHALL say that the weekly update fills the watchlist. Setting the target or
turning it off SHALL take effect on the page without a reload. The progress and result of a run that is
already going SHALL stay visible.

#### Scenario: Target is set

- **WHEN** an administrator saves a target of 10%
- **THEN** the tile's inputs and its button SHALL be disabled and the tile SHALL say why

#### Scenario: Target turned off

- **WHEN** an administrator turns the target off
- **THEN** the tile SHALL be usable again

#### Scenario: Empty watchlist with a target

- **WHEN** the watchlist is empty and a target is set
- **THEN** the page SHALL say that the weekly update will fill it instead of pointing to the discovery

### Requirement: Monthly update on the Assets page

The Assets page SHALL show, for the shown universe, the baseline index, the target and current number of
stocks, and the last update with its date, numbers of changes or error, and a link to its detail view. An
administrator SHALL be able to preview a target, save it and turn it off there; other users SHALL only see
it. The page SHALL say that portfolios sell removed stocks right away and when a new target takes effect.

#### Scenario: Save after the preview

- **WHEN** an administrator enters 130
- **THEN** saving SHALL only be possible after the preview for 130 was shown

#### Scenario: Keep a stock

- **WHEN** the preview lists ASML as a stock to remove and the administrator chooses to keep it
- **THEN** the stock SHALL be pinned and the preview SHALL be updated

#### Scenario: Other user

- **WHEN** a user without the admin role opens the page
- **THEN** the page SHALL show the index, the target and the last update without a way to change them

#### Scenario: No target

- **WHEN** no target is set
- **THEN** the page SHALL say that the monthly update is off and SHALL still show the baseline index

#### Scenario: Failed update

- **WHEN** the last update failed
- **THEN** the page SHALL show that it failed and why

#### Scenario: Allowed range

- **WHEN** an administrator enters 350 for the S&P MidCap 400
- **THEN** the page SHALL name the allowed range from 55 to 300 and SHALL NOT offer a preview

### Requirement: Pins and removals of universe stocks

The asset list SHALL mark stocks that are pinned in or being removed from the shown universe. The detail
page SHALL let an administrator pin and unpin a stock in each universe it belongs to.

#### Scenario: Pinned stock

- **WHEN** an administrator pins a stock on its detail page
- **THEN** the list SHALL mark it as pinned

#### Scenario: Stock being removed

- **WHEN** a portfolio could not sell a removed stock yet
- **THEN** the list SHALL mark the stock as being removed

### Requirement: Stock recommendations are disabled while a target is set

While the shown universe has a target number of stocks, the "Recommend assets" tile SHALL NOT let a user
choose stocks and SHALL say that the monthly update adds them. Crypto SHALL stay available. Setting the
target or turning it off SHALL take effect on the page without a reload.

#### Scenario: Target is set

- **WHEN** an administrator saves a target
- **THEN** stocks SHALL be disabled in the tile, crypto SHALL be selectable, and the tile SHALL say why

#### Scenario: Target turned off

- **WHEN** an administrator turns the target off
- **THEN** stocks SHALL be selectable again

#### Scenario: Universe without a target

- **WHEN** only the S&P 500 has a target and a user switches to the S&P MidCap 400
- **THEN** stocks SHALL be selectable in the tile

### Requirement: Universe updates in the Runs view

The Runs view SHALL list the monthly universe updates among the other runs, sorted by time, each with its
type, universe, status, numbers of added, removed and moved stocks, and duration. A "Universe" filter
SHALL show only them. Every signed-in user SHALL see them, whatever the choice of users, with an empty
session and owner.

#### Scenario: All runs

- **WHEN** a user opens the Runs view after a rebalance, a watchlist update and a universe update
- **THEN** all three SHALL be listed by time and the total SHALL count them

#### Scenario: Only universe updates

- **WHEN** a user selects the "Universe" filter
- **THEN** only universe updates SHALL be listed

#### Scenario: Phone

- **WHEN** a user opens the Runs view on a phone
- **THEN** all filters SHALL be reachable and the page SHALL NOT scroll horizontally

#### Scenario: Updates of two universes

- **WHEN** both universes were updated on the same day
- **THEN** both updates SHALL be listed and SHALL name their universe

### Requirement: Detail view of a universe update

A user SHALL be able to open a universe update from the Runs view. The detail view SHALL show its
universe, time, status, duration and target, and the added, removed and moved stocks with a reason each.
For a failed update it SHALL show the error.

#### Scenario: Stocks changed

- **WHEN** a user opens an update that added 2 stocks, removed 1 and moved 1
- **THEN** the view SHALL show all four with their reasons

#### Scenario: Failed update

- **WHEN** a user opens a failed update
- **THEN** the view SHALL show that it failed and why

#### Scenario: Unknown update

- **WHEN** a user opens the address of an update that does not exist
- **THEN** the view SHALL say that it could not be loaded and link to the runs

### Requirement: Universe removals on the portfolio page

The portfolio detail page SHALL label a trade and a run caused by the removal of a universe stock as
"Universe removal", distinct from watchlist removals, rebalances and stop-losses.

#### Scenario: Sale after a removal

- **WHEN** a user views a portfolio that sold a stock removed from the universe
- **THEN** the trade and the run SHALL be labelled "Universe removal"

### Requirement: Explanation of the difference from the target

While the shown universe has a target, the Assets page SHALL explain that the number of stocks can be about
10% above or below it, and why.

#### Scenario: More stocks than the target

- **WHEN** the target is 150 and the universe has 156 stocks
- **THEN** the page SHALL show both numbers and the explanation

#### Scenario: No target

- **WHEN** no target is set
- **THEN** the page SHALL NOT show the explanation

### Requirement: Universe switch on the Assets page

The Assets page SHALL let the user switch between the universes. The name of the shown universe and its
index SHALL be visible, and the composition charts, AI evaluation, monthly update, adding, recommendations
and list SHALL refer to it. The chosen universe SHALL be part of the page address, so that a reload and a
link keep it. Without a choice it SHALL be the S&P 500.

#### Scenario: Switch the universe

- **WHEN** a user chooses the S&P MidCap 400 on the Assets page
- **THEN** every section of the page SHALL show that universe

#### Scenario: Empty universe

- **WHEN** a user opens a universe without stocks
- **THEN** the page SHALL say that it has no stocks yet and that setting a target fills it, and SHALL NOT request an AI evaluation

#### Scenario: Back from a detail page

- **WHEN** a user opens a stock from the S&P MidCap 400 list and returns
- **THEN** the page SHALL still show the S&P MidCap 400

### Requirement: Removing a stock from the shown universe

The delete control of the Assets page SHALL remove a stock from the shown universe only. Before it does so,
the page SHALL say whether another list keeps the stock or the stock will be deleted.

#### Scenario: Also on the watchlist

- **WHEN** a user removes a stock from the S&P MidCap 400 universe that is on the watchlist
- **THEN** the page SHALL say that it stays on the watchlist, and it SHALL disappear from the shown universe

### Requirement: Lists on the asset detail page

The detail page of a stock SHALL name every list it belongs to, with its pin and removal mark in each. A
crypto asset SHALL be shown as available in every universe.

#### Scenario: Stock in two lists

- **WHEN** a user opens a stock that is pinned in the S&P MidCap 400 universe and is on the watchlist
- **THEN** the page SHALL name both lists and show the pin at the S&P MidCap 400

### Requirement: Choosing the universe of a portfolio

The build forms for AI and rules-based portfolios SHALL let the user choose one universe, with the S&P 500
preselected. Each choice SHALL show its number of eligible stocks and say in plain words what kind of
companies it holds. The form SHALL say that the choice cannot be changed later. A universe without eligible
stocks SHALL be disabled with the reason. The choice SHALL be hidden for a crypto-only portfolio.

#### Scenario: Build a MidCap portfolio

- **WHEN** a user chooses the S&P MidCap 400 and submits the form
- **THEN** the UI SHALL request a portfolio with that universe

#### Scenario: Universe is empty

- **WHEN** the S&P MidCap 400 universe has no eligible stock
- **THEN** its choice SHALL be disabled and SHALL say that it has no stocks yet

#### Scenario: Benchmark suggestion

- **WHEN** a user chooses the S&P MidCap 400 and has not changed the benchmark
- **THEN** the form SHALL select the S&P MidCap 400 benchmark, and the user SHALL be able to change it

### Requirement: Universe in portfolio lists and details

The portfolio lists and the detail view of an AI or rules-based portfolio SHALL show its universe. A
crypto-only portfolio SHALL show none.

#### Scenario: Telling portfolios apart

- **WHEN** a user has one portfolio for each universe
- **THEN** the list SHALL show the universe of each

### Requirement: Reference index of the watchlist in the app

The app SHALL make clear that the S&P 500 is the reference index of the watchlist. The Watchlist page SHALL
say that its size is a percentage of the S&P 500 universe and that a stock leaves it when it joins the S&P
500. Next to the watchlist option of every build form and on the detail view of a portfolio that includes
the watchlist, the app SHALL name the S&P 500 as its reference index.

#### Scenario: Watchlist page

- **WHEN** a user opens the Watchlist page, with or without a target
- **THEN** the page SHALL show "Reference index: S&P 500" and what it means

#### Scenario: Watchlist option with the MidCap universe

- **WHEN** a user chooses the S&P MidCap 400 in a build form
- **THEN** the text of the watchlist option SHALL say that the portfolio sells a watchlist stock that joins the S&P 500

### Requirement: Choosing the stocks of a bot from several universes

The stock selection of the bot form and of the bot backtest form SHALL offer the eligible stocks of all
universes, each once and with its universe, and SHALL offer all stocks of one universe, which the user
chooses. The name of the universe SHALL stay visible after the choice.

#### Scenario: All stocks of one universe

- **WHEN** a user chooses all stocks of the S&P MidCap 400 and creates the bot
- **THEN** the UI SHALL request a bot for that universe

#### Scenario: Single stocks

- **WHEN** a user searches for a stock in the bot form
- **THEN** the result SHALL show which universe the stock belongs to

### Requirement: Explanation of the extra watchlist update

While a watchlist target is set, the Watchlist page SHALL tell every user that the watchlist is also
updated after each monthly update of the S&P 500 universe, because stocks can move from it into that
universe.

#### Scenario: Target set

- **WHEN** a target is set and any user opens the Watchlist page
- **THEN** the page SHALL show this explanation

#### Scenario: No target

- **WHEN** no target is set
- **THEN** the page SHALL NOT show it
