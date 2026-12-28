"""The weekly review of the watchlist: what the agent is asked and what it answers."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from pydantic import BaseModel, Field

from cadence.assets.constants import MIN_AVG_DAILY_TURNOVER_USD, MIN_PRICE_USD

#: Upper bound on web searches in one review, so that it ends before the turn limit.
REVIEW_SEARCH_BUDGET = 12

REVIEW_INSTRUCTIONS = """
You maintain a European (EUR) investor's watchlist of EMERGING US companies: young,
fast-growing names from promising sectors that may have a short listing history or a
smaller market capitalization. You compare the companies on the watchlist with each
other and with companies that could take their place. Use the web_search tool to check
recent facts about growth, news and valuation. Base your answer on tool results from
this run. Judge the business and its prospects, not the length of its price history.
Give one short, concrete reason for every company you name. Only name valid US exchange
ticker symbols of common stock, never ETFs, funds or crypto. Do not invent tickers.
""".strip()


@dataclass(frozen=True)
class ReviewedStock:
    """A stock on the watchlist as shown to the agent."""

    ticker: str
    name: str | None
    sector: str | None
    added_on: date
    market_cap_usd: float | None


@dataclass(frozen=True)
class WatchlistReviewRequest:
    """The watchlist and what has to change.

    ``excess`` stocks must go because the list is too long. Otherwise ``missing``
    stocks can be added and up to ``replacement_limit`` replaced by better ones.
    """

    stocks: Sequence[ReviewedStock]
    excluded_tickers: Sequence[str]
    excess: int
    missing: int
    replacement_limit: int
    candidate_count: int


class StockWithReason(BaseModel):
    """A stock the agent names, and why."""

    ticker: str = Field(description="US exchange ticker symbol, e.g. RKLB")
    reason: str = Field(description="One short sentence that explains the choice")


class WatchlistReview(BaseModel):
    """The agent's answer."""

    removals: list[StockWithReason] = Field(
        default_factory=list,
        description="Watchlist stocks to remove, the weakest first",
    )
    candidates: list[StockWithReason] = Field(
        default_factory=list,
        description="New stocks to add, the best first",
    )


def _stock_line(stock: ReviewedStock) -> str:
    market_cap = (
        "unknown market cap"
        if stock.market_cap_usd is None
        else f"market cap {stock.market_cap_usd / 1e9:,.1f} bn USD"
    )
    return (
        f"- {stock.ticker}: {stock.name or 'unknown name'}, "
        f"{stock.sector or 'unknown sector'}, {market_cap}, "
        f"on the watchlist since {stock.added_on.isoformat()}"
    )


def _reduction_task(request: WatchlistReviewRequest) -> str:
    return f"""
The watchlist is too long. Name exactly {request.excess} of its stocks to remove: the
ones with the weakest prospects, the weakest first. Do not propose new stocks.
""".strip()


def _growth_task(request: WatchlistReviewRequest) -> str:
    return f"""
1. Name the stocks on the watchlist for which you found a clearly better new company,
   the weakest first, at most {request.replacement_limit}. Name none if you found nothing
   better; changes without a clear advantage only cost trading fees.
2. Propose up to {request.candidate_count} new emerging companies, the best first.
   {request.missing} of them fill free places; the others replace the stocks from step 1.

New stocks must be US-listed common stock that a US brokerage trades, with a price above
{MIN_PRICE_USD:,.0f} USD and an average daily turnover of at least
{MIN_AVG_DAILY_TURNOVER_USD:,.0f} USD. A short price history or a small market
capitalization is no obstacle. Never propose one of these tickers, which are already
tracked or were removed recently:
  {", ".join(request.excluded_tickers) or "none"}
""".strip()


def build_watchlist_review_prompt(request: WatchlistReviewRequest) -> str:
    """The exact text sent to the agent for ``request``."""
    stocks = "\n".join(map(_stock_line, request.stocks)) or "The watchlist is empty."
    task = _reduction_task(request) if request.excess else _growth_task(request)
    return f"""
Current watchlist:
{stocks}

{task}

Use at most {REVIEW_SEARCH_BUDGET} web searches, then answer.
""".strip()
