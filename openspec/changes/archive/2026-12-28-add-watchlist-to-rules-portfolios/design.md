# Design

## Context

- `paper_trading_sessions.include_watchlist` exists, `AIBuildParams` carries it, and the rebalance flow
  already loads watchlist assets for a session that has it on. That also covers asset names, order
  sizes and the check for stocks Alpaca does not trade.
- Only the stocks the rules rank come from `eligible_stocks`, which reads universe stocks and is shared
  with both kinds of backtest and the bots.
- `is_eligible` is true only if all four criteria pass. The results per criterion are stored in
  `criteria_results`. On QA, 7 of 18 watchlist stocks fail, all only because of the 5-year history.
- `decide_live` refuses to trade when fewer than 80% of the stocks can be ranked. This protects against
  selling because of missing prices.

## Goals / Non-Goals

**Goals:**

- Watchlist stocks compete with universe stocks under the same ranking, indicators and weights.
- Portfolios without the option, backtests and bots decide exactly as before.

**Non-Goals:**

- Separate limits or weights for watchlist stocks.
- Changing how AI portfolios choose their candidates.

## Decisions

### Ignore the history criterion for watchlist stocks

A watchlist stock counts if every stored criterion except `history` passed. Requiring `is_eligible`
would shut out young companies, which is what the watchlist is for. The rules bring their own minimum of
220 closes in about a year, so a stock without enough prices is never bought. Price, turnover and market
cap stay required, because they protect against stocks that are hard to trade.

### Keep `eligible_stocks` unchanged

The rules rebalance adds the watchlist stocks to the result of `eligible_stocks`. A parameter on the
shared function would make it easy to let them into backtests by mistake. A stock that was removed from
the watchlist is missing from the list and is sold by the existing rule "no longer eligible".

### Measure the 80% on the universe only

`decide_live` gets the watchlist stocks as a separate argument. It ranks both groups together, but
compares the ranked universe stocks with all universe stocks. If the watchlist counted, young companies
could block a rebalance, or watchlist prices could hide missing universe prices.

The stored run keeps `eligible_stocks` and `ranked_stocks` as totals of both groups, so its page needs no
change. An error message names the universe numbers.

### Interface

`RulesPortfolioBuildRequest` gets `include_watchlist: bool = False`. The form uses the label of the AI
form and says which stocks count and that the choice is fixed. The detail page moves the existing
"Watchlist assets" entry out of the part shown only for AI portfolios. The Watchlist page says that
portfolios trade its stocks only if they include the watchlist, and that bots never do.

## Risks / Trade-offs

- [The places are 10% of the ranked stocks, so the option can add one or two positions] → Intended: the
  same rule on a longer list.
- [Emerging companies often have high past returns and rank high, so such a portfolio can swing more] →
  The option is off by default, and the stop-loss is available.
- [The option was never backtested] → The rules are the same. Past watchlists are not stored, so a
  backtest would only show today's selection.
- [The stored criteria are from the day the stock was added] → Same as for universe stocks today. The
  weekly watchlist update checks them again.

## Migration Plan

Deploy backend and frontend together. No migration and no new setting. After a rollback, a portfolio
with the option decides on universe stocks only and sells its watchlist stocks at the next rebalance.
