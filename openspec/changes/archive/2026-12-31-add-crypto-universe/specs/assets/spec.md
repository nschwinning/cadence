## ADDED Requirements

### Requirement: Scope of the evaluation's suggestions

Suggestions of an AI evaluation SHALL stay within what Cadence can trade, long only and without leverage or
derivatives: US-listed individual stocks in a stock universe, tradable crypto in the Crypto universe. They
SHALL NOT name ETFs, funds, fixed income, cash equivalents or foreign listings, but MAY name the US listing
or ADR of a foreign stock. The evaluation of one kind of universe SHALL NOT suggest the other kind or call
its absence a gap.

#### Scenario: Stock universe without crypto

- **WHEN** the S&P 500 universe is evaluated
- **THEN** the prompt SHALL say that crypto is kept in its own universe and SHALL ask for stocks only

#### Scenario: Crypto universe

- **WHEN** the Crypto universe is evaluated
- **THEN** the prompt SHALL ask for tradable crypto only and SHALL name no index and no sector

## MODIFIED Requirements

### Requirement: Adding an asset to a universe

A client SHALL be able to name the universe a ticker is added to; without one it SHALL be the S&P 500. A
stock that is already stored because of another list SHALL join the chosen universe without a second
record. The system SHALL refuse with 422 to add crypto to a stock universe or a stock to the Crypto
universe, name the universe that fits, and store nothing.

#### Scenario: Universe named

- **WHEN** a client adds a new stock to the S&P MidCap 400 universe
- **THEN** the stock SHALL be a member of that universe only

#### Scenario: Stock is stored because of another list

- **WHEN** a client adds a ticker to the S&P MidCap 400 universe that is only on the watchlist
- **THEN** the system SHALL respond 201, the stock SHALL be in both lists, and no second record SHALL exist

#### Scenario: Add crypto

- **WHEN** a client adds `BTC-USD` to the Crypto universe
- **THEN** the asset SHALL be a member of the Crypto universe only

#### Scenario: Crypto in a stock universe

- **WHEN** a client adds `BTC-USD` to the S&P 500 universe
- **THEN** the system SHALL answer 422, say that crypto belongs to the Crypto universe, and store nothing

#### Scenario: Stock in the Crypto universe

- **WHEN** a client adds `AAPL` to the Crypto universe
- **THEN** the system SHALL answer 422, say that stocks belong to a stock universe, and store nothing

### Requirement: Lists in asset reads

Each asset read SHALL report the lists the asset belongs to, with its pin and its removal mark in each. The
filter of the asset list by one universe SHALL return only the assets of that universe.
Without this filter the list SHALL contain the assets of all universes, each once.

#### Scenario: Filter by universe

- **WHEN** a client requests the asset list filtered to the S&P MidCap 400 universe
- **THEN** the system SHALL return the stocks of that universe and no crypto asset

#### Scenario: Stock in two lists

- **WHEN** a stock is in the S&P MidCap 400 universe and on the watchlist
- **THEN** both filtered lists SHALL contain it, and it SHALL report both lists

#### Scenario: Filter by the Crypto universe

- **WHEN** a client requests the asset list filtered to the Crypto universe
- **THEN** the system SHALL return only the crypto assets, and each SHALL report the Crypto universe as its only list

### Requirement: Evaluations of several universes

The system SHALL keep the AI evaluation of each universe separately. The prompt SHALL name the evaluated
universe and its index, if it has one, and SHALL contain only its assets. For a stock universe it SHALL ask
only for suggestions of stocks, for the Crypto universe only for suggestions of crypto. A universe without
an asset SHALL NOT be evaluated.

#### Scenario: Evaluations of two universes

- **WHEN** an evaluation of the S&P MidCap 400 universe is generated while one of the S&P 500 universe exists
- **THEN** both SHALL be stored and the one of the S&P 500 universe SHALL stay unchanged

#### Scenario: Universe without stocks

- **WHEN** an evaluation is requested for a stock universe without a stock
- **THEN** the system SHALL answer 409, call no AI and store nothing

#### Scenario: Evaluation of a stock universe

- **WHEN** an evaluation of the S&P 500 universe is generated while the Crypto universe has assets
- **THEN** the prompt SHALL contain no crypto asset and SHALL say that crypto is not part of this universe

#### Scenario: Evaluation of the Crypto universe

- **WHEN** an evaluation of the Crypto universe is generated
- **THEN** the prompt SHALL contain only its assets, SHALL name no index and no sector, and SHALL ask only for crypto the brokerage trades

#### Scenario: Crypto universe is empty

- **WHEN** an evaluation is requested for the empty Crypto universe
- **THEN** the system SHALL answer 409, call no AI and store nothing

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

- **WHEN** a client adds a ticker (after normalization) that is already in the chosen universe, or that is
  on the watchlist while the S&P 500 universe is chosen
- **THEN** the system SHALL NOT create a second record and SHALL respond 409

#### Scenario: Unknown ticker

- **WHEN** a client adds a ticker the provider cannot resolve to usable data
- **THEN** the system SHALL respond 422 and SHALL NOT persist a partial record

#### Scenario: Market data temporarily unavailable

- **WHEN** the market-data provider fails or times out while adding an asset
- **THEN** the system SHALL respond 503 and SHALL NOT persist a partial record

### Requirement: Classify assets by universe membership

The system SHALL record the lists of every asset: a stock is in one or more stock universes or on the
watchlist, a crypto asset only in the Crypto universe. Manual and recommended additions SHALL join the
chosen universe. Membership and eligibility SHALL NOT change each other. Every internal read of a universe
SHALL contain only its own assets. Trading candidates SHALL also include the watchlist, if the user chose
it, and the Crypto universe, if the asset scope of an AI portfolio includes crypto.

#### Scenario: Existing assets are universe members

- **WHEN** the membership classification is introduced over an existing universe
- **THEN** every pre-existing universe stock SHALL be a member of the S&P 500 universe and continue to
  appear and behave exactly as before

#### Scenario: Manual and universe-recommendation adds are universe members

- **WHEN** an asset is added manually by ticker, or added by a universe-targeted recommendation run
- **THEN** the system SHALL persist the asset as a member of the universe the add or the run names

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

#### Scenario: Read a single asset

- **WHEN** a user opens an asset by its id or ticker
- **THEN** the system SHALL return it, whatever lists it is in

### Requirement: Generate and persist an AI evaluation of the asset universe

The system SHALL generate an AI evaluation of an entire universe as markdown with key findings, and keep
one per universe with its time and a fingerprint of the universe; a new one replaces it. It SHALL assess
diversification, concentration, quality, gaps and unpriceable listings. The prompt SHALL list every asset
with ticker and name, flag ineligible ones, and group stocks by sector. Suggested additions SHALL name
only assets that are not in the universe.

#### Scenario: Generate an evaluation

- **WHEN** an evaluation is generated for a non-empty universe
- **THEN** the system summarizes the universe (number of assets, eligibility counts,
  foreign/unpriceable listings and the roster of holdings, and for a stock universe
  the counts by sector and the concentration), requests an AI narrative with bulleted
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
- **THEN** the prompt given to the AI states that the universe may only hold
  US-tradable individual stocks, or for the Crypto universe only tradable crypto, is managed long-only, and cannot hold
  ETFs, funds, fixed-income, cash-equivalents, or foreign listings, so that the
  evaluation's suggestions propose only in-scope actions and do not recommend
  unsupported instrument classes

#### Scenario: Prompt lists the current holdings so suggestions avoid duplicates

- **WHEN** an evaluation is generated for a universe that already holds a set of
  assets
- **THEN** the prompt lists those assets (ticker and name, with ineligible holdings
  flagged, grouped by sector in a stock universe), and instructs the AI to suggest
  only additions whose tickers are not already in that roster, so the evaluation
  does not recommend adding an asset the universe already contains

### Requirement: Crypto assets are a first-class, tradable universe member

The system SHALL allow crypto assets to be added to the Crypto universe and SHALL classify
them as crypto from the market-data provider's instrument type. A crypto asset's
missing equity-only attributes (such as sector) SHALL be a valid state and SHALL NOT
prevent it from being added or traded. Eligibility SHALL remain informational and
SHALL NOT be a precondition for the AI to trade a universe asset.

#### Scenario: Add a crypto asset

- **WHEN** a client adds a crypto ticker (e.g. `BTC-USD`) to the Crypto universe that the
  provider reports as a cryptocurrency
- **THEN** the system SHALL store it in the Crypto universe classified as crypto, with a
  null sector treated as valid

#### Scenario: Crypto included as a trading candidate

- **WHEN** the AI build or rebalance of a portfolio whose scope includes crypto reads its candidates
- **THEN** the assets of the Crypto universe SHALL be presented as candidates alongside its equities,
  regardless of their eligibility flag
