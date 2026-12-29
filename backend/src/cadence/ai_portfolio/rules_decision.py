"""What the fixed portfolio rules decide for a live portfolio, and the record of it.

Closes come fresh from Alpaca at every decision, because ``price_history`` keeps closes from
before a stock split unadjusted.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from cadence.ai_portfolio.constants import RULE_STRATEGY_KEYS, RULE_VARIANTS, RuleVersion
from cadence.ai_portfolio.errors import RulesPricesError
from cadence.assets.category import AssetCategory
from cadence.backtests.bars import HistoricalBars
from cadence.backtests.calendar import MARKET_TIMEZONE, trading_days
from cadence.backtests.constants import PORTFOLIO_DEFAULT_FEED, BacktestBarSize
from cadence.backtests.documents import Document, Stock
from cadence.portfolio_rules.rules import (
    VARIANTS,
    Action,
    ConditionKey,
    PortfolioDecision,
    decide,
    read_market,
)

#: Calendar days that contain the 258 trading days the rules look at.
_HISTORY_DAYS = 400
_MIN_RANKED_SHARE = 0.8


class ConditionRecord(Document):
    key: ConditionKey
    passed: bool
    value: float | None
    #: What the value is compared with.
    reference: float | None


class StockRecord(Document):
    """One stock on the decision day; without a rank its prices were not enough."""

    ticker: str
    rank: int | None
    score: float | None
    #: Target share of the portfolio.
    weight: float
    trend_passed: bool | None
    confirmation_passed: bool | None
    conditions: list[ConditionRecord]
    #: ``None`` for a stock that was neither held nor bought.
    action: Action | None
    reason: str | None


class RulesRecord(Document):
    """A rules-based rebalance as stored with its run."""

    rule_version: RuleVersion
    #: The day of the last closes used.
    decision_day: date
    positions: int
    rank_limit: int
    eligible_stocks: int
    ranked_stocks: int
    stocks: list[StockRecord]


@dataclass(frozen=True)
class LiveDecision:
    decision: PortfolioDecision
    record: RulesRecord


def decide_live(
    source: HistoricalBars,
    strategy_key: str,
    *,
    stocks: Sequence[Stock],
    young_companies: Sequence[Stock] = (),
    held: Collection[str],
    must_not_buy: Collection[str],
    run_date: date,
) -> LiveDecision:
    """Apply the portfolio's rules to the closes up to the last trading day before ``run_date``.

    ``young_companies`` are ranked together with ``stocks``, but only ``stocks`` decide whether
    enough can be ranked: young companies must neither block a rebalance nor hide missing prices.

    Raises:
        RulesPricesError: if the closes cannot be loaded or too few stocks can be ranked.
    """
    yesterday = run_date - timedelta(days=1)
    history = trading_days(yesterday - timedelta(days=_HISTORY_DAYS), yesterday)
    decision_day = history[-1]
    closes = _load_closes(source, [*stocks, *young_companies], history[0], decision_day)
    decision = decide(
        read_market(closes, history, decision_day),
        VARIANTS[RULE_VARIANTS[strategy_key]],
        eligible=dict.fromkeys(closes, AssetCategory.STOCK),
        held=held,
        must_not_buy=must_not_buy,
    )
    tickers = {stock.ticker for stock in stocks}
    ranked = sum(stock.ticker in tickers for stock in decision.ranking)
    if not stocks or ranked < _MIN_RANKED_SHARE * len(stocks):
        raise RulesPricesError(
            f"Only {ranked} of {len(stocks)} eligible universe stocks have enough prices up to "
            f"{decision_day}; at least {_MIN_RANKED_SHARE:.0%} are needed. No order was placed."
        )
    record = RulesRecord(
        rule_version=next(
            version for version, key in RULE_STRATEGY_KEYS.items() if key == strategy_key
        ),
        decision_day=decision_day,
        positions=decision.positions,
        rank_limit=decision.rank_limit,
        eligible_stocks=len(closes),
        ranked_stocks=len(decision.ranking),
        stocks=_stock_records(decision),
    )
    return LiveDecision(decision=decision, record=record)


def _load_closes(
    source: HistoricalBars, stocks: Sequence[Stock], start: date, end: date
) -> dict[str, dict[date, float]]:
    """Daily closes by ticker; a stock without bars gets an empty entry."""
    tickers = {stock.symbol: stock.ticker for stock in stocks}
    closes: dict[str, dict[date, float]] = {stock.ticker: {} for stock in stocks}
    if not tickers:
        return closes
    try:
        bars = source.fetch(
            list(tickers), BacktestBarSize.ONE_DAY, PORTFOLIO_DEFAULT_FEED, start, end
        )
        for symbol, bar in bars:
            closes[tickers[symbol]][bar.timestamp.astimezone(MARKET_TIMEZONE).date()] = bar.close
    except Exception as exc:
        raise RulesPricesError(
            f"The prices for the rules could not be loaded ({exc}). No order was placed."
        ) from exc
    return closes


def _stock_records(decision: PortfolioDecision) -> list[StockRecord]:
    """Every ranked stock with its decision, then the held stocks without a rank."""
    decisions = {item.ticker: item for item in decision.decisions}
    records = []
    for stock in decision.ranking:
        made = decisions.pop(stock.ticker, None)
        records.append(
            StockRecord(
                ticker=stock.ticker,
                rank=stock.rank,
                score=stock.score,
                weight=decision.weights.get(stock.ticker, 0.0),
                trend_passed=stock.reading.trend_passed,
                confirmation_passed=stock.reading.confirmation_passed,
                conditions=[
                    ConditionRecord(
                        key=condition.key,
                        passed=condition.passed,
                        value=condition.value,
                        reference=condition.reference,
                    )
                    for condition in stock.reading.conditions
                ],
                action=made.action if made else None,
                reason=made.reason if made else None,
            )
        )
    records += [
        StockRecord(
            ticker=made.ticker,
            rank=None,
            score=None,
            weight=decision.weights.get(made.ticker, 0.0),
            trend_passed=None,
            confirmation_passed=None,
            conditions=[],
            action=made.action,
            reason=made.reason,
        )
        for made in decisions.values()
    ]
    return records
