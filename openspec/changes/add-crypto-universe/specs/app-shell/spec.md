## ADDED Requirements

### Requirement: Crypto universe on the Assets page

For the Crypto universe the Assets page SHALL show the AI evaluation, adding, recommendations and the asset
list with search and sorting. It SHALL say that Crypto follows no index and is not updated automatically.
It SHALL NOT show a monthly update, a sector chart, sector filter or column, or pins.

#### Scenario: Open the Crypto universe

- **WHEN** a user chooses Crypto on the Assets page
- **THEN** the page SHALL list only crypto assets and SHALL say that this universe has no index and no monthly update

#### Scenario: Add crypto

- **WHEN** a user adds `ETH-USD` while Crypto is shown
- **THEN** the UI SHALL request to add it to the Crypto universe

#### Scenario: Wrong universe

- **WHEN** a user adds `ETH-USD` while the S&P 500 is shown
- **THEN** the page SHALL show the reason and name the Crypto universe

### Requirement: Sector chart on the Assets page

For a stock universe the Assets page SHALL show its composition by sector as a donut chart. Each slice SHALL
be sized by the share of its sector, and the total SHALL be shown in the center. Instead of a permanent
legend, hovering or focusing a slice SHALL show its label, number and percentage. Without entries the page
SHALL show an empty-state message. The Dashboard SHALL NOT show this chart.

#### Scenario: Stock universe

- **WHEN** a user opens a stock universe with stocks in several sectors
- **THEN** the page SHALL show one donut chart by sector with the total in its center and no chart by category

#### Scenario: Slice details

- **WHEN** a user hovers or focuses a slice
- **THEN** the page SHALL show the sector, its number of stocks and its percentage of the total

#### Scenario: No entries

- **WHEN** the stock universe has no stock with a sector
- **THEN** the page SHALL show an empty-state message instead of the chart

### Requirement: No category figures on the Assets page

The Assets page SHALL show no chart, filter or column by category, because all assets of a universe have
the same one.

#### Scenario: Any universe

- **WHEN** a user opens any of the three universes
- **THEN** the page SHALL offer no category filter and SHALL show no category chart or column

## MODIFIED Requirements

### Requirement: Universe switch on the Assets page

The Assets page SHALL let the user switch between the S&P 500, the S&P MidCap 400 and Crypto. The name of
the shown universe and its index, if it has one, SHALL be visible, and every section of the page SHALL
refer to it. The chosen universe SHALL be part of the page address, so that a reload and a
link keep it. Without a choice it SHALL be the S&P 500.

#### Scenario: Switch the universe

- **WHEN** a user chooses the S&P MidCap 400 on the Assets page
- **THEN** every section of the page SHALL show that universe

#### Scenario: Empty universe

- **WHEN** a user opens a stock universe without stocks
- **THEN** the page SHALL say that it has no stocks yet and that setting a target fills it, and SHALL NOT request an AI evaluation

#### Scenario: Back from a detail page

- **WHEN** a user opens a stock from the S&P MidCap 400 list and returns
- **THEN** the page SHALL still show the S&P MidCap 400

#### Scenario: Empty Crypto universe

- **WHEN** a user opens the Crypto universe while it is empty
- **THEN** the page SHALL say that it has no assets yet and that they can be added or recommended, and SHALL NOT request an AI evaluation

#### Scenario: Reload with Crypto

- **WHEN** a user reloads the page while Crypto is shown
- **THEN** the page SHALL still show Crypto

### Requirement: Removing a stock from the shown universe

The delete control of the Assets page SHALL remove an asset from the shown universe only. Before it does so,
the page SHALL say whether another list keeps the asset or it will be deleted.

#### Scenario: Also on the watchlist

- **WHEN** a user removes a stock from the S&P MidCap 400 universe that is on the watchlist
- **THEN** the page SHALL say that it stays on the watchlist, and it SHALL disappear from the shown universe

#### Scenario: Crypto

- **WHEN** a user removes a coin from the Crypto universe
- **THEN** the page SHALL say that it is in no other list and will be deleted

### Requirement: Lists on the asset detail page

The detail page of an asset SHALL name every list it belongs to, with its pin and removal mark in each. For
a crypto asset it SHALL name the Crypto universe and offer no pin.

#### Scenario: Stock in two lists

- **WHEN** a user opens a stock that is pinned in the S&P MidCap 400 universe and is on the watchlist
- **THEN** the page SHALL name both lists and show the pin at the S&P MidCap 400

#### Scenario: Crypto asset

- **WHEN** a user opens a crypto asset
- **THEN** the page SHALL name the Crypto universe as its only list

### Requirement: Choosing the universe of a portfolio

The build forms for AI and rules-based portfolios SHALL let the user choose one stock universe, with the
S&P 500 preselected. Each choice SHALL show its number of eligible stocks and say in plain words what kind of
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

#### Scenario: Stocks and crypto

- **WHEN** a user chooses stocks and crypto in the AI form
- **THEN** the form SHALL say that the portfolio uses the chosen stock universe and the Crypto universe

#### Scenario: Crypto only

- **WHEN** a user chooses crypto only in the AI form
- **THEN** the form SHALL hide the choice of a stock universe and SHALL say that crypto comes from the Crypto universe

### Requirement: Universe in portfolio lists and details

The portfolio lists and the detail view of an AI or rules-based portfolio SHALL show the universes it uses:
its stock universe, "Crypto" for a crypto-only portfolio, or both for a portfolio with stocks and crypto.

#### Scenario: Telling portfolios apart

- **WHEN** a user has one portfolio for each universe
- **THEN** the list SHALL show the universe of each

#### Scenario: Stocks and crypto

- **WHEN** an AI portfolio with the S&P 500 universe may hold stocks and crypto
- **THEN** its list entry and detail view SHALL show "S&P 500 + Crypto"

#### Scenario: Crypto only

- **WHEN** an AI portfolio may hold crypto only
- **THEN** its list entry and detail view SHALL show "Crypto"

### Requirement: Weekly update on the Watchlist page

The Watchlist page SHALL show the target size in percent and as a number of stocks, the current size, and
the last update with its date, the number of added and of removed stocks, or its error, and a link to the
update's detail view. An administrator SHALL be able to set, change and turn off the target there; other
users SHALL only see it. Before a target is saved, the page SHALL say that portfolios sell removed stocks
right away. A stock being removed SHALL be marked in the table.

#### Scenario: Administrator enters a target

- **WHEN** an administrator enters 10% with 135 stocks in the S&P 500 universe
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

### Requirement: Stock recommendations are disabled while a target is set

The "Recommend assets" tile SHALL request stocks for a stock universe and crypto for the Crypto universe,
without a choice of category. While the shown stock universe has a target number of stocks, the tile SHALL
be disabled and SHALL say that the monthly update adds stocks. For Crypto it SHALL stay available. Setting the
target or turning it off SHALL take effect on the page without a reload.

#### Scenario: Target is set

- **WHEN** an administrator saves a target
- **THEN** the tile SHALL be disabled and SHALL say why

#### Scenario: Target turned off

- **WHEN** an administrator turns the target off
- **THEN** the tile SHALL be available again

#### Scenario: Universe without a target

- **WHEN** only the S&P 500 has a target and a user switches to the S&P MidCap 400
- **THEN** the tile SHALL be available

#### Scenario: Crypto

- **WHEN** both stock universes have a target and a user starts a recommendation while Crypto is shown
- **THEN** the UI SHALL request a run for the Crypto universe

### Requirement: Dashboard universe section

The Dashboard SHALL present a universe section with a range-independent balance summary per universe and range-dependent performers. Each SHALL name its universe and show the eligible versus ineligible split and, for a stock universe, the number of sectors represented and the largest sector's share, and SHALL be marked as reflecting the current composition rather than the selected range. The performers SHALL show the best and worst tracked assets by market return over the selected range, and SHALL carry an indication of the active range so that the user can see the balance does not change with the range.

#### Scenario: Balance summary and performers shown

- **WHEN** the Dashboard renders the universe section
- **THEN** it SHALL show the current eligibility split and, for a stock universe, the sectors represented and the largest sector's share, alongside the best and worst tracked assets by market return over the selected range

#### Scenario: Performers follow the range

- **WHEN** a user changes the selected range
- **THEN** the best/worst performers SHALL update to that range while the balance summary stays unchanged

#### Scenario: Section distinguishes current-composition balance from range-scoped performers

- **WHEN** the Dashboard renders the universe section
- **THEN** the balance summary SHALL be marked as current composition and the best/worst performers SHALL carry an indication of the active range, so the differing scopes within the one section are evident

#### Scenario: Two universes have stocks

- **WHEN** both stock universes have stocks
- **THEN** the section SHALL show one named balance summary for each

#### Scenario: Crypto

- **WHEN** the Crypto universe has assets
- **THEN** the section SHALL show a summary named "Crypto" with their number and eligibility split and without sector figures

### Requirement: Dashboard figure-scope legibility

The Dashboard SHALL make visually clear, for every figure it presents, whether that figure is scoped to the selected range or is a point-in-time/current figure that does not change with the range, so a user understands why some numbers move when the range selector changes and others do not. The Dashboard SHALL organise its figures into three scopes and signal each scope to the user:

- **Range-scoped** figures — the aggregate and per-session realised profit/loss, unrealised profit/loss, return, and fees; the combined equity curve; the automation failed-run count; the recent-activity feed; and the universe best/worst performers — SHALL be presented grouped with the range-scoped performance region and SHALL carry an indication of the active range they cover.
- The **point-in-time current portfolio value** (net asset value) SHALL be presented separately from the range-scoped performance figures and marked as a current, live figure (as of now), consistent with the live-data indicator used elsewhere in the application.
- The **current-composition** universe balance summary (asset counts, eligible-versus-ineligible split, sectors represented, and largest sector share) SHALL be marked as reflecting the current composition rather than the selected range.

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

### Requirement: Asset universe AI evaluation panel

The Assets page SHALL render an AI universe evaluation panel, below the sector chart if
there is one. The panel SHALL show the evaluation's markdown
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
- **THEN** a panel, below the sector chart in a stock universe, shows the narrative, the key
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

## REMOVED Requirements

### Requirement: Asset-composition donut charts

**Reason**: Each universe now has only one category, so a chart by category would always show one slice, and
crypto has no sectors.

**Migration**: "Sector chart on the Assets page" keeps the chart by sector for the stock universes.
