# Design

## Context

`add-multiple-universes` stores the lists of a stock in `asset_lists`. Crypto has no row there; two functions
in `assets/lists.py` (`in_lists`, `is_kept`) add it to every universe as a special case. This is why crypto is
counted, evaluated and recommended everywhere, and why it raises the target size of the watchlist.

`UniverseKey` names the two universes that follow an index. Targets, monthly updates, portfolios, bots and
backtests all depend on the fact that every value has an index.

## Goals / Non-Goals

**Goals:**

- Crypto is a list like the others, and the special case disappears.
- No existing portfolio gets other candidates, sells anything or loses its history.

**Non-Goals:**

- An index, a target, pins or automatic updates for crypto.
- Portfolios without a stock universe other than the existing crypto-only scope.
- Crypto in rules-based portfolios, bots, orchestrators or backtests.
- Filling the Crypto universe. It starts with the coins that are stored today.

## Decisions

### Crypto is a row in `asset_lists`

`AssetList` gets the value `crypto`, and every crypto asset gets one row. `in_lists` and `is_kept` then need
no special case, and the watchlist target is right without a change to its code. The alternative, filtering
by category in every reader, keeps the special case and spreads it over more places.

### Two types: universes with an index, and all universes

`UniverseKey` stays as it is, so everything that needs an index keeps rejecting `crypto` with 422 by itself. A
new `AssetUniverse` with all three values is used where a universe is only a list of assets: adding, listing,
evaluation, recommendations, dashboard. Adding `crypto` to `UniverseKey` would force every user of targets,
index sources and benchmarks to handle a value that can never occur there.

`UNIVERSE_LISTS` becomes two constants: all three universes for the asset list and the performers, and the two
stock universes for bots and backtests.

### `GET /universes` returns two kinds

Each entry has a `kind`: `index` with today's fields, or `crypto` with key, name, number of assets and number of
eligible assets. In TypeScript this is a discriminated union, so a form that offers targets or portfolio
universes can only use entries of the kind `index`. The alternative, one shape with empty index fields, would
need a check in every place that reads them.

### The list depends on the category

`add_asset` takes a list for each allowed category instead of one list and a set of categories. A manual add
or a recommendation run for a stock universe allows only stocks, one for Crypto only crypto. An AI portfolio
allows what its scope allows: stocks into its stock universe, crypto into the Crypto universe. It cannot name
the list beforehand, because the category is known only after the provider's answer. A category without a
list is refused with 422 and a text that names the universe that fits.

### AI portfolios always include the Crypto list

`lists_of` returns the Crypto list for every AI portfolio, and the asset scope keeps filtering by category as
today. A scope that is changed later therefore needs no other change. Rules-based portfolios do not get the
list, because the selection of young companies does not look at a scope.

The stored `universe` of a portfolio stays its stock universe, also for crypto-only portfolios, where it is
not shown. The app derives the displayed names from `universe` and `asset_types`.

### Separate prompts for crypto

The evaluation and the recommender get a text for crypto without index, sectors and countries, and the texts
for stock universes lose crypto. The evaluation of a stock universe says that crypto is kept separately, so
that the AI does not name it as a gap.

## Risks / Trade-offs

- **A reader still relies on crypto being in every universe** → search for every use of `UNIVERSE_LISTS`,
  `in_lists` and `is_kept`; tests compare the candidates of a mixed and a crypto-only portfolio before and
  after.
- **Bots or backtests get crypto through the wider list** → they use the constant for stock universes; the
  existing tests for ineligible tickers cover it.
- **Clients that add crypto without naming a universe get 422** → the app always names it, and the message
  says what to do.
- **The evaluation of the S&P 500 is outdated once** → accepted; the page shows it, and a user refreshes it.

## Migration Plan

1. One migration after `d8f0b2c4e6a9` inserts a `crypto` row for each asset of the category crypto that has
   none. It changes no other data.
2. The downgrade removes these rows and the evaluation of the Crypto universe, and sets recommendation runs
   for Crypto to `sp500`, which the older version can read. It loses no asset, price or trade.
3. The change reaches QA with `release/2026.22`. A rollback needs the downgrade before the older version
   starts.
