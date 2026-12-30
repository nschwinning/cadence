## ADDED Requirements

### Requirement: Adding an asset to a universe

A client SHALL be able to name the universe a ticker is added to; without one it SHALL be the S&P 500. A
stock that is already stored because of another list SHALL join the chosen universe without a second
record. A crypto asset SHALL be added for all universes at once.

#### Scenario: Universe named

- **WHEN** a client adds a new stock to the S&P MidCap 400 universe
- **THEN** the stock SHALL be a member of that universe only

#### Scenario: Stock is stored because of another list

- **WHEN** a client adds a ticker to the S&P MidCap 400 universe that is only on the watchlist
- **THEN** the system SHALL respond 201, the stock SHALL be in both lists, and no second record SHALL exist

### Requirement: Lists in asset reads

Each asset read SHALL report the lists the stock belongs to, with its pin and its removal mark in each. The
filter of the asset list by one universe SHALL return the stocks of that universe and all crypto assets.
Without this filter the list SHALL contain the assets of all universes, each once.

#### Scenario: Filter by universe

- **WHEN** a client requests the asset list filtered to the S&P MidCap 400 universe
- **THEN** the system SHALL return the stocks of that universe and the crypto assets

#### Scenario: Stock in two lists

- **WHEN** a stock is in the S&P MidCap 400 universe and on the watchlist
- **THEN** both filtered lists SHALL contain it, and it SHALL report both lists

### Requirement: Evaluations of several universes

The system SHALL keep the AI evaluation of each universe separately. The prompt SHALL name the evaluated
universe and its index and SHALL contain only its stocks and crypto. A universe without a stock SHALL NOT be
evaluated.

#### Scenario: Evaluations of two universes

- **WHEN** an evaluation of the S&P MidCap 400 universe is generated while one of the S&P 500 universe exists
- **THEN** both SHALL be stored and the one of the S&P 500 universe SHALL stay unchanged

#### Scenario: Universe without stocks

- **WHEN** an evaluation is requested for a universe without a stock
- **THEN** the system SHALL answer 409, call no AI and store nothing

## MODIFIED Requirements

### Requirement: Add an asset by ticker

The system SHALL allow a client to add an asset by its ticker symbol. The system SHALL normalize the ticker (trim and uppercase), fetch market and profile data from the market-data provider, derive metrics, and evaluate eligibility before any persistence occurs. The system SHALL support only tradeable categories — **stock** and **crypto**; an asset the provider classifies as any other category (for example ETF, fund, or other) SHALL be rejected and SHALL NOT be persisted. Tradability SHALL be authoritative: before persistence the system SHALL look the asset up on the brokerage and SHALL reject it unless the brokerage lists it as tradable, and it SHALL capture the brokerage's canonical symbol and store it on the asset. If the brokerage is unconfigured or unreachable, the add SHALL fail and nothing SHALL be persisted. The stored asset SHALL include ticker, name, category, sector, exchange, currency, the brokerage's canonical symbol, profile fields, derived metrics, an eligibility flag, and the per-criterion evaluation results.

#### Scenario: Successfully add a new asset

- **WHEN** a client POSTs a valid, previously unseen ticker classified as stock or crypto that the brokerage lists as tradable
- **THEN** the system fetches its data, evaluates eligibility, stores the brokerage's canonical symbol, persists the asset, and responds 201 with the full asset record including its criteria results

#### Scenario: Unsupported category

- **WHEN** a client adds a ticker the provider classifies as a category other than stock or crypto (for example an ETF, mutual fund, or other instrument)
- **THEN** the system SHALL respond 422 naming the unsupported category and SHALL NOT persist the asset

#### Scenario: Not tradable on the brokerage

- **WHEN** a client adds a ticker of a supported category that the brokerage does not list, or lists as not tradable (for example a non-US listing such as `BAYN.DE`)
- **THEN** the system SHALL respond 422 indicating the asset is not tradable and SHALL NOT persist the asset

#### Scenario: Brokerage unavailable

- **WHEN** the brokerage is unconfigured or unreachable while adding an asset
- **THEN** the system SHALL respond 503 and SHALL NOT persist a partial record

#### Scenario: Duplicate ticker

- **WHEN** a client adds a ticker (after normalization) that is already in the chosen universe, that is an
  existing crypto asset, or that is on the watchlist while the S&P 500 universe is chosen
- **THEN** the system SHALL NOT create a second record and SHALL respond 409

#### Scenario: Unknown ticker

- **WHEN** a client adds a ticker the provider cannot resolve to usable data
- **THEN** the system SHALL respond 422 and SHALL NOT persist a partial record

#### Scenario: Market data temporarily unavailable

- **WHEN** the market-data provider fails or times out while adding an asset
- **THEN** the system SHALL respond 503 and SHALL NOT persist a partial record

### Requirement: List assets with pagination, search, sorting, and filtering

The system SHALL return a paginated list of assets with a total count. It SHALL support a bounded page
size chosen from an allowed set, an offset, a case-insensitive substring search over ticker and name,
sorting by an allowed field and direction with deterministic tie-breaking, and repeatable filters by
category and by sector validated against the known value sets. It SHALL also support filtering by one
universe or the watchlist; without this filter it SHALL return no stock that is only on the watchlist.

#### Scenario: Default listing

- **WHEN** a client requests the asset list without parameters
- **THEN** the system SHALL return the first page of the assets of all universes and their total count

#### Scenario: Filter by membership

- **WHEN** a client requests the asset list filtered to the watchlist
- **THEN** the system SHALL return only watchlist stocks with the total reflecting that filtered set

#### Scenario: Search and filter

- **WHEN** a client provides a search term and one or more category/sector filters
- **THEN** the system SHALL return only assets matching the search term AND all
  supplied filters, with the total reflecting the filtered set

#### Scenario: Invalid pagination or sort parameter

- **WHEN** a client supplies a page size, sort field, direction, category, sector, or list outside the
  allowed set
- **THEN** the system SHALL respond with a validation error (422)

### Requirement: Delete an asset

The system SHALL allow removal of a stock from one list, and of an asset as a whole, by its identifier. A
stock removed from its last list SHALL be deleted. Deleting an asset SHALL cascade to its dependent
snapshot data. A bot that trades or traded the asset SHALL NOT prevent the removal.

#### Scenario: Delete an existing asset

- **WHEN** a client deletes an existing asset by id without naming a list
- **THEN** the system SHALL remove the asset and its snapshots and respond 204

#### Scenario: Asset of a bot

- **WHEN** a client deletes an asset that a running or stopped bot refers to
- **THEN** the system SHALL remove the asset and respond 204, and the bot SHALL stay unchanged

#### Scenario: Remove from one of two lists

- **WHEN** a client removes a stock from the S&P MidCap 400 universe that is also on the watchlist
- **THEN** the system SHALL respond 204, and the stock SHALL stay on the watchlist

#### Scenario: Remove from the last list

- **WHEN** a client removes a stock from its only list
- **THEN** the system SHALL delete the stock and respond 204

#### Scenario: Not in the list

- **WHEN** a client removes a stock from a list that does not contain it
- **THEN** the system SHALL respond 404 and change nothing

### Requirement: Classify assets by universe membership

The system SHALL record for every stock its **memberships**: one or more universes (tradable, curated) and
the watchlist (emerging, tracked candidates that only portfolios including the watchlist may trade).
Manual adds and universe-recommendation additions SHALL join the chosen universe, and every universe stock
existing before this change SHALL be in the S&P 500 universe. Membership SHALL be **orthogonal to
eligibility** — a watchlist asset is still evaluated and carries an eligibility flag; its membership does
not change its eligibility and its eligibility does not change its membership.

Every internal read of a universe SHALL be restricted to its own stocks and crypto, so that stocks that
are only on the watchlist or in another universe never participate as trading candidates, in the
recommender's exclusion/aggregate inputs, or in the universe evaluation. The only exception SHALL be a
portfolio whose user chose to include watchlist assets: its trading candidates also contain them. Reading
or deleting a single asset by id/ticker SHALL work regardless of its membership.

#### Scenario: Existing assets are universe members

- **WHEN** the membership classification is introduced over an existing universe
- **THEN** every pre-existing universe stock SHALL be a member of the S&P 500 universe and continue to
  appear and behave exactly as before

#### Scenario: Manual and universe-recommendation adds are universe members

- **WHEN** an asset is added manually by ticker, or added by a universe-targeted recommendation run
- **THEN** the system SHALL persist a stock as a member of the universe the add or the run names

#### Scenario: Watchlist assets are excluded from universe reads

- **WHEN** a portfolio without the watchlist option or a bot reads trading candidates, the recommender
  computes its exclusion/aggregate inputs, or the universe evaluation summarizes the universe
- **THEN** only assets of the universe concerned SHALL be included, and stocks that are only on the
  watchlist SHALL be excluded

#### Scenario: A watchlist asset can be an ineligible member

- **WHEN** a watchlist asset fails one or more maturity criteria (for example insufficient history or market
  capitalization)
- **THEN** the system SHALL still store it as a watchlist stock with its eligibility flag set to false and
  its per-criterion results recorded

#### Scenario: Portfolio that includes the watchlist

- **WHEN** a portfolio built with the watchlist option is rebalanced
- **THEN** watchlist assets SHALL be among its trading candidates

### Requirement: Generate and persist an AI evaluation of the asset universe

The system SHALL generate an AI-authored evaluation of an entire universe and persist one current
evaluation per universe. The evaluation SHALL be markdown narrative plus bulleted key findings (strengths,
concerns, and suggestions) assessing diversification, sector/category concentration, quality, notable
gaps, and foreign or unpriceable listings. The persisted record SHALL include the generated content, the
time it was generated, and a fingerprint of the universe captured at generation time. Generating a new
evaluation SHALL replace its previous record; no history is retained.

The prompt given to the AI SHALL include the universe's current roster of
holdings grouped by sector, with each holding identified by its ticker and name,
ineligible holdings flagged, and crypto grouped as its own section, so the AI
knows exactly which assets are already present. The evaluation's suggestions
SHALL NOT recommend adding any asset that is already in the universe; suggested
additions SHALL name only tickers absent from the provided roster.

The evaluation SHALL respect Cadence's supported trading scope: the universe may
only contain US Alpaca-tradable individual equities and crypto, managed long-only
with full-universe weight allocation (no shorting, leverage, options, or
derivatives), and SHALL NOT hold ETFs, mutual funds, bond funds, fixed-income
instruments, cash-equivalent or money-market funds, or foreign (non-US-listed)
securities. The evaluation's suggestions SHALL stay within that scope — for
example adding specific individual stocks or crypto, reducing concentration,
addressing quality or sector gaps, or resolving foreign/unpriceable listings to
their US listing or ADR — and SHALL NOT recommend any instrument class Cadence
does not support.

#### Scenario: Generate an evaluation

- **WHEN** an evaluation is generated for a non-empty universe
- **THEN** the system summarizes the universe (counts by category and sector,
  eligibility counts, concentration, foreign/unpriceable listings, and the
  sector-grouped roster of holdings), requests an AI narrative with bulleted
  findings, and stores the content together with the generation time and the
  universe fingerprint

#### Scenario: Only one current evaluation is kept

- **WHEN** an evaluation already exists and a new one is generated
- **THEN** the stored record (content, fingerprint, and generation time) is
  replaced by the new evaluation and no prior evaluation remains

#### Scenario: AI provider unavailable during generation

- **WHEN** generation is requested but the AI provider cannot be reached or returns
  no usable result
- **THEN** no evaluation is stored or replaced and the caller receives an error
  indicating the evaluation could not be generated

#### Scenario: Suggestions stay within the supported scope

- **WHEN** an evaluation is generated
- **THEN** the prompt given to the AI states that Cadence's universe may only hold
  US-tradable individual stocks and crypto, is managed long-only, and cannot hold
  ETFs, funds, fixed-income, cash-equivalents, or foreign listings, so that the
  evaluation's suggestions propose only in-scope actions and do not recommend
  unsupported instrument classes

#### Scenario: Prompt lists the current holdings so suggestions avoid duplicates

- **WHEN** an evaluation is generated for a universe that already holds a set of
  assets
- **THEN** the prompt lists those assets grouped by sector (ticker and name, with
  ineligible holdings flagged and crypto grouped), and instructs the AI to suggest
  only additions whose tickers are not already in that roster, so the evaluation
  does not recommend adding an asset the universe already contains

### Requirement: Flag the evaluation as outdated when the universe changes

On read, the system SHALL recompute a fingerprint over the current state of the evaluated universe and
compare it to the fingerprint stored with the evaluation. The evaluation SHALL be reported as outdated
when the two fingerprints differ. The fingerprint SHALL be derived from each asset's mutable attributes so
that it changes when assets are added or removed and when an existing asset's attributes change (including
the nightly metric refresh).

#### Scenario: Universe unchanged since generation

- **WHEN** the evaluation is read and no asset has changed since it was generated
- **THEN** the evaluation is reported as not outdated

#### Scenario: Asset added or removed since generation

- **WHEN** an asset has been added to or removed from the universe since the
  evaluation was generated
- **THEN** reading the evaluation reports it as outdated

#### Scenario: Existing asset changed since generation

- **WHEN** an existing asset's attributes have changed since the evaluation was
  generated (for example a metric refresh or eligibility change)
- **THEN** reading the evaluation reports it as outdated

#### Scenario: Another universe changed

- **WHEN** a stock was added to the S&P MidCap 400 universe only
- **THEN** the evaluation of the S&P 500 universe SHALL NOT become outdated

### Requirement: Pinned universe stocks

An administrator SHALL be able to pin and unpin a stock in one universe, whether a target is set or not. A
stock added by hand to a universe with a target SHALL be pinned there at once. Stocks that existed before
this change SHALL NOT be pinned. Pinning a stock that is already being removed SHALL be refused. Assets
SHALL report in which universe they are pinned.

#### Scenario: Pin a stock

- **WHEN** an administrator pins ASML
- **THEN** no universe update SHALL remove it until it is unpinned

#### Scenario: Added by hand with a target

- **WHEN** an administrator adds a stock by ticker to a universe with the target 130
- **THEN** the stock SHALL be pinned

#### Scenario: Added by hand without a target

- **WHEN** an administrator adds a stock by ticker to a universe without a target
- **THEN** the stock SHALL NOT be pinned

#### Scenario: Already being removed

- **WHEN** an administrator pins a stock that is being removed
- **THEN** the system SHALL answer 409

#### Scenario: Not a universe stock

- **WHEN** an administrator pins a crypto asset, or a stock in a universe that does not contain it
- **THEN** the system SHALL answer 422

#### Scenario: Not an administrator

- **WHEN** a user without the admin role pins a stock
- **THEN** the system SHALL answer 403
