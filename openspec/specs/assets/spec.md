# assets Specification

## Purpose
Lets a user build and curate a universe of tradeable assets sourced from public market data, with a consistent eligibility judgement, so downstream recommendation and trading features operate on a known, vetted set of instruments.

## Requirements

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

### Requirement: View asset detail with a daily snapshot

The system SHALL provide detail for a single asset by ticker, including a cached once-per-day snapshot (current price, previous close, short description, volume figures, and a recent close-price history). At most one snapshot SHALL exist per asset per calendar day; concurrent detail requests on the same day SHALL converge on a single snapshot. The detail response SHALL also include the asset's available SEC EDGAR fundamentals when a fundamentals record exists for the asset, and SHALL report fundamentals as absent (null) when none has been fetched. Including fundamentals SHALL NOT trigger a fundamentals fetch and SHALL NOT fail the detail request when fundamentals are absent.

#### Scenario: Fetch detail for a known asset

- **WHEN** a client requests detail for an existing ticker
- **THEN** the system SHALL return the asset plus its snapshot for the current day, fetching and caching the snapshot if not already present

#### Scenario: Detail includes available fundamentals

- **WHEN** a client requests detail for an asset that has a stored fundamentals record
- **THEN** the system SHALL include that asset's fundamentals in the detail response

#### Scenario: Detail reports absent fundamentals

- **WHEN** a client requests detail for an asset that has no stored fundamentals record
- **THEN** the system SHALL return the detail with fundamentals reported as absent, without fetching fundamentals and without failing the request

#### Scenario: Detail for an unknown asset

- **WHEN** a client requests detail for a ticker that is not in the universe
- **THEN** the system SHALL respond 404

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

### Requirement: Fetch and persist company fundamentals from SEC EDGAR

When a stock (equity) asset is created — through any creation path (a manual add
or an AI recommendation run, for any universe membership) — the system SHALL fetch
its company fundamentals from SEC EDGAR — resolving the ticker to a CIK via
EDGAR's published ticker→CIK mapping, then reading the company's reported facts —
and SHALL persist them associated with the asset. The stored fundamentals SHALL
capture revenue, margin inputs (for example gross/operating/net figures), cash
flow, earnings, and company details available from the filing data. Fundamentals
persistence SHALL be general-purpose per asset, holding at most one fundamentals
record per asset. Creating a crypto asset SHALL NOT trigger a fundamentals fetch,
and the absence of a fundamentals record for a crypto asset SHALL be a valid
state.

Fetching SHALL degrade gracefully: if EDGAR has no CIK for the ticker, returns
no usable facts, or is unreachable, asset creation SHALL still succeed with the
fundamentals recorded as unavailable (or partially populated) rather than
failing the whole operation. All EDGAR network access SHALL be confined to a
single provider seam so it can be faked in tests with no network.

#### Scenario: Fundamentals fetched on watchlist asset creation

- **WHEN** a watchlist equity asset is created and EDGAR has reported facts for
  its ticker
- **THEN** the system SHALL persist the asset's fundamentals (revenue, margins,
  cash flow, earnings, company details) linked to the asset

#### Scenario: Fundamentals fetched on a non-watchlist stock asset creation

- **WHEN** a stock (equity) asset is created outside the watchlist — a manual add
  or a universe-targeted recommendation run — and EDGAR has reported facts for its
  ticker
- **THEN** the system SHALL persist the asset's fundamentals (revenue, margins,
  cash flow, earnings, company details) linked to the asset

#### Scenario: Crypto asset creation does not fetch fundamentals

- **WHEN** a crypto asset is created
- **THEN** the system SHALL NOT fetch fundamentals for it, and the asset SHALL be
  created with no fundamentals record

#### Scenario: EDGAR has no data for the ticker

- **WHEN** a stock asset is created but EDGAR has no CIK or no usable facts for
  the ticker
- **THEN** the system SHALL still create the asset and SHALL record its
  fundamentals as unavailable rather than failing creation

#### Scenario: EDGAR is unreachable

- **WHEN** the EDGAR provider errors or times out during stock asset creation
- **THEN** the system SHALL still create the asset and SHALL record its
  fundamentals as unavailable, leaving the asset otherwise intact

### Requirement: Periodically refresh stock fundamentals on a quarterly schedule

The system SHALL provide a periodic refresh job that re-fetches SEC EDGAR company
fundamentals for **every stock asset** in the universe and persists the refreshed
data, keeping fundamentals current with quarterly filings rather than frozen at
each asset's first fetch. The refresh SHALL cover all assets classified as stock
regardless of universe membership (universe or watchlist) and regardless of
eligibility or brokerage tradability; crypto assets SHALL be excluded. On each
run the refresh SHALL re-fetch **all** in-scope stock assets — it SHALL NOT skip
assets based on how recently their fundamentals were last fetched — and SHALL
upsert each asset's single fundamentals record (creating it when absent,
otherwise overwriting the stored source, status, CIK, and figures) and advance
its fetched-at timestamp.

The refresh SHALL be **best-effort per asset**: a failure to fetch or persist one
asset's fundamentals SHALL NOT abort the batch or prevent the remaining assets
from being refreshed, and — consistent with the existing fetch behavior — an
asset whose ticker EDGAR cannot resolve, that returns no usable facts, or that is
unreachable SHALL have its fundamentals recorded as unavailable (or partially
populated) rather than causing an error. All EDGAR network access SHALL remain
confined to the existing provider seam so the refresh can be exercised in tests
with no network.

The refresh SHALL return a summary of the run — at least the number of stock
assets considered and the number refreshed — so the outcome is observable.

The refresh SHALL be invokable through a dedicated endpoint intended for
scheduled invocation, guarded by the shared cron-token secret: a request without
a valid cron token SHALL be rejected and SHALL NOT run the refresh, and the
scheduled cadence SHALL default to quarterly and SHALL be configurable.

#### Scenario: Refresh re-fetches fundamentals for all stock assets

- **WHEN** the fundamentals refresh runs and the universe contains stock assets
- **THEN** the system SHALL fetch SEC EDGAR fundamentals for every stock asset and
  upsert each asset's fundamentals record, advancing its fetched-at timestamp,
  regardless of when that asset's fundamentals were previously fetched

#### Scenario: Crypto assets are excluded from the refresh

- **WHEN** the fundamentals refresh runs and the universe contains both stock and
  crypto assets
- **THEN** the system SHALL refresh fundamentals only for the stock assets and
  SHALL NOT attempt to fetch fundamentals for the crypto assets

#### Scenario: One asset's failure does not abort the batch

- **WHEN** the fundamentals refresh runs and EDGAR has no data for, or errors on,
  one or more stock assets
- **THEN** the system SHALL record those assets' fundamentals as unavailable (or
  partially populated) and SHALL still refresh the remaining stock assets

#### Scenario: Refresh reports a summary

- **WHEN** the fundamentals refresh completes
- **THEN** the system SHALL report a summary including at least the number of
  stock assets considered and the number refreshed

#### Scenario: Refresh endpoint requires the cron token

- **WHEN** the fundamentals refresh endpoint is called without a valid cron token
- **THEN** the system SHALL reject the request and SHALL NOT run the refresh

#### Scenario: Refresh endpoint runs with a valid cron token

- **WHEN** the fundamentals refresh endpoint is called with a valid cron token
- **THEN** the system SHALL run the refresh across the stock assets and return the
  run summary

### Requirement: Crypto assets are a first-class, tradable universe member

The system SHALL allow crypto assets to be added to the universe and SHALL classify
them as crypto from the market-data provider's instrument type. A crypto asset's
missing equity-only attributes (such as sector) SHALL be a valid state and SHALL NOT
prevent it from being added or traded. Eligibility SHALL remain informational and
SHALL NOT be a precondition for the AI to trade a universe asset.

#### Scenario: Add a crypto asset

- **WHEN** a client adds a crypto ticker (e.g. `BTC-USD`) that the provider reports
  as a cryptocurrency
- **THEN** the system SHALL store it in the universe classified as crypto, with a
  null sector treated as valid

#### Scenario: Crypto included as a trading candidate

- **WHEN** the AI build or rebalance reads the asset universe
- **THEN** crypto assets SHALL be presented as candidates alongside equities,
  regardless of their eligibility flag

### Requirement: USD-based eligibility evaluation

The system SHALL evaluate each asset against category-specific eligibility criteria expressed in USD, converting non-USD figures using a current FX rate. Equities SHALL be evaluated against minimum price, minimum average daily turnover, minimum market capitalization, and minimum available history. Crypto SHALL be evaluated against a distinct profile that OMITS the per-unit price criterion (per-unit price is not meaningful for crypto) and applies its own thresholds for average daily turnover, market capitalization, and available history; relative to equities, crypto's history threshold SHALL be shorter and its liquidity and market-capitalization floors higher. A category without a specific profile SHALL use the equity profile. The system SHALL record, per asset, each evaluated criterion's name, pass/fail outcome, observed value, and threshold, and SHALL set an overall eligibility flag that is true only when every criterion in the asset's profile passes. A missing (unresolved) metric SHALL fail its criterion. The normalized metrics the system stores and exposes for an asset (market capitalization and average daily turnover) SHALL be denominated in USD.

#### Scenario: Eligible asset

- **WHEN** an asset meets every threshold in its category's profile
- **THEN** the system SHALL mark it eligible and store each criterion result

#### Scenario: Ineligible asset

- **WHEN** an asset fails one or more thresholds in its category's profile
- **THEN** the system SHALL mark it ineligible and store the failing criterion results with observed values and thresholds

#### Scenario: Crypto is not evaluated on per-unit price

- **WHEN** a crypto asset is evaluated
- **THEN** the system SHALL NOT include a price criterion in its results, and a low per-unit price SHALL NOT by itself make the asset ineligible

#### Scenario: Crypto applies its own thresholds on shared criteria

- **WHEN** a crypto asset clears the equity market-capitalization or turnover floors but not the higher crypto floors
- **THEN** the system SHALL mark the corresponding crypto criteria as failed

#### Scenario: Non-USD figures are normalized to USD

- **WHEN** an asset reports its market data in a currency other than USD
- **THEN** the system SHALL convert its price, market capitalization, and average daily turnover to USD using a current FX rate before evaluating them against the USD thresholds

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

### Requirement: Lazy-fill the evaluation on first read

The system SHALL generate and persist the evaluation the first time it is read when
none exists yet, and SHALL return the stored evaluation without regenerating on
subsequent reads.

#### Scenario: First read with no evaluation

- **WHEN** the evaluation is read and none has ever been generated
- **THEN** the system generates one, persists it, and returns it

#### Scenario: Subsequent read returns the stored evaluation

- **WHEN** the evaluation is read and a current evaluation already exists
- **THEN** the system returns the stored evaluation without generating a new one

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

### Requirement: Read and refresh the asset universe evaluation via the API

The system SHALL expose an endpoint to read the current evaluation — returning its
content, its generation time, and whether it is outdated — and an endpoint to
refresh (regenerate) it on demand. The read endpoint SHALL lazy-fill when no
evaluation exists; the refresh endpoint SHALL always regenerate and replace the
stored evaluation.

#### Scenario: Read the current evaluation

- **WHEN** a client requests the current evaluation
- **THEN** the response includes the narrative, the key findings, the generation
  time, and an outdated flag computed against the current universe

#### Scenario: Refresh the evaluation on request

- **WHEN** a client requests a refresh
- **THEN** the system regenerates the evaluation against the current universe,
  replaces the stored record, and returns the new evaluation reported as not
  outdated

#### Scenario: Read an empty universe

- **WHEN** the evaluation is read while the universe contains no assets
- **THEN** the system does not call the AI provider and the response indicates no
  evaluation is available

### Requirement: Backfill the brokerage symbol for unverified assets

The system SHALL provide a one-off, re-runnable operation that resolves the brokerage's canonical symbol for existing assets that lack one (assets whose stored brokerage symbol is absent because they were added before add-time brokerage verification). For each such asset, the system SHALL look the asset up on the brokerage using the asset's category to determine its asset class, and SHALL store the brokerage's canonical symbol when the brokerage lists the asset as tradable. An asset the brokerage does not list, or lists as not tradable, SHALL be left without a brokerage symbol so it remains identifiable as not tradable. The operation SHALL be fail-open — a failure resolving one asset SHALL be recorded and skipped without aborting the rest — and SHALL be idempotent, so it may be re-run safely and only ever fills in assets still missing a symbol. The operation SHALL report how many assets it updated. The operation SHALL NOT alter assets that already have a brokerage symbol.

#### Scenario: Resolve a tradable legacy asset

- **WHEN** the backfill runs and an asset without a brokerage symbol is listed by the brokerage as tradable
- **THEN** the system SHALL store the brokerage's canonical symbol on that asset (even when it differs from the asset's ticker) and count it as updated

#### Scenario: Leave a genuinely untradable asset flagged

- **WHEN** the backfill runs and an asset without a brokerage symbol is not listed by the brokerage, or is listed as not tradable
- **THEN** the system SHALL leave that asset without a brokerage symbol so it remains identifiable as not tradable, and SHALL NOT count it as updated

#### Scenario: One asset's failure does not abort the pass

- **WHEN** the backfill runs and resolving one asset raises an error
- **THEN** the system SHALL record the failure, leave that asset without a brokerage symbol, and continue resolving the remaining assets

#### Scenario: Idempotent and non-destructive on re-run

- **WHEN** the backfill is run again after a previous run
- **THEN** the system SHALL only attempt assets still missing a brokerage symbol and SHALL NOT modify assets that already have one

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
