## ADDED Requirements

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

## MODIFIED Requirements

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
