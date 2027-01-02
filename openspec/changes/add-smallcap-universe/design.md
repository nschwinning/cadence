# Design

## Context

`UNIVERSES` describes each stock universe with its limits, its page on Wikipedia and the file of its index
fund. `WebIndexSource` loads both, `check_lists` compares them, and `plan_update` needs the sector of every
index stock before it can split the target.

For the S&P SmallCap 600 this pair does not work. Wikipedia's page is outdated: it lacks 26 of 603 current
members and names 26 former ones, which is more than the allowed difference of 10. The files of State Street
are current. On 2026-12-29, SPSM (603 stocks) and SLYG with SLYV (604 stocks) differed in one stock, a
leftover share of RKLB. The files contain no sectors.

## Goals / Non-Goals

**Goals:**

- The new universe uses the same update, preview, history, job and checks as the other two.
- The S&P 500 and the S&P MidCap 400 keep their sources and results.

**Non-Goals:**

- A paid or registered data provider.
- A second reference index for the watchlist, or orchestrators on other universes.
- Other limits for small companies. The existing criteria (price, turnover, market value, history) apply.
- A setting for the sources in the app.

## Decisions

### State Street's files are both lists

SPSM gives the weights, SLYG and SLYV together give the members. The older of the two dates counts for the
members. The difference limit stays 10 and the size limit is 580 to 620.

Alternatives: Wikipedia as the second list fails the check today and would need a limit of about 60, which
hides real errors. The file of iShares (IJR) cannot be downloaded by a program: its address returned a web
page in every test. Equibles needs an account and does not allow automatic downloads outside it.

### Wikipedia gives the sector, the market data provider the rest

Wikipedia's page knows the official sector of 577 of the 603 stocks, and the provider knows all 26 others. The
provider's sectors are translated to those of the index (for example "Technology" to "Information
Technology", "Basic Materials" to "Materials").

The provider alone would need about two minutes for each preview, and it puts 11% of the stocks into another
sector than the index does. One request per missing stock took about 0.2 seconds, so 26 take about 6 seconds.

The limit of 100 missing stocks stops an update when the page is badly outdated, instead of sending hundreds
of requests. The limit of 10 stocks without any sector matches the allowed difference between two lists.

### A stock without a sector is treated like a stock in only one list

It is part of `BaselineIndex.keys` but not of `stocks`. The existing plan then keeps it when it is in the
universe and never adds it. No new case is needed in `plan_update`.

### The source of the members belongs to the universe

`Universe` says where its members come from: a page with members and sectors, or fund files plus a page
for sectors only. `IndexLists` carries the name and, if known, the date of each list, so that messages name
the right source instead of always "Wikipedia". `WebIndexSource` gets the market data provider, which the job
and the preview route already have available. The company of a stock is the first six characters of its number
in the holdings file, so that share classes such as UA and UAA count as one company.

### Only tickers of letters count as stocks

The reader of the holdings files skips tickers that are not letters with an optional class, such as `RTYH7`,
`2200963D` or `CASH_USD`. This also applies to SPY and MDY, where today such entries count as a difference.

### IJR is the comparison in backtests

Portfolio backtests can start in February 2017. SPSM follows the S&P SmallCap 600 only since 24 January 2020
and followed other indexes before. IJR moved with the index in every period tested since 2014. `Universe`
therefore gets a separate field for the comparison fund; for the other two it is the fund they use today.

### The preview gets its own time limit

The app stops every request after 20 seconds. A preview with up to 100 provider requests can take longer, so
it gets a limit of 60 seconds, like closing a portfolio has its own limit.

## Risks / Trade-offs

- **All three files come from one company** → a file that is outdated, incomplete or unreadable is noticed. A
  member that State Street reports wrongly in all files is not. The size and age limits reduce the damage,
  and at most 5% of the target leaves an oversized sector per update.
- **Wikipedia's page becomes more outdated** → the provider covers up to 100 stocks. Beyond that the update
  fails with a readable reason and the universe stays as it is.
- **The provider's sector differs from the official one** → affects only missing stocks, about 4% today. The
  shares can shift by a few stocks.
- **Promoted companies are sold** → a stock that grows into the S&P MidCap 400 leaves this universe, and its
  portfolios sell it. This follows the index and is the same as between the existing universes.
- **Paper trading looks better than real trading** → small companies have wider spreads. The universe keeps
  the turnover limit of $2 million per day; backtests offer a higher slippage.
- **More stocks make the daily jobs longer** → start on QA with a target of 100 to 150 and check their
  duration before raising it.

## Migration Plan

1. No database migration. The deployment adds an empty universe and one benchmark, whose prices the daily job
   loads.
2. An administrator sets the target after a preview. With several universes due, the S&P SmallCap 600 is
   updated by the third hourly run.
3. This change needs no steps for a rollback while the universe has no target and no stocks and nothing uses
   the new benchmark. Afterwards the older version cannot read the affected data, so errors are fixed with a
   new release.
