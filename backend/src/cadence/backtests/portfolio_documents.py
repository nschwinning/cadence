"""The JSON documents stored with a portfolio backtest."""

from __future__ import annotations

from datetime import date

from cadence.assets.category import UniverseKey
from cadence.backtests.documents import Document, Stock
from cadence.backtests.metrics import Costs
from cadence.backtests.portfolio_simulator import TradingLimits
from cadence.broker.models import OrderSide
from cadence.portfolio_rules.rules import Action, ConditionKey, RuleParameters, RuleVariant
from cadence.strategy_bots.constants import MarketDataFeed


class PortfolioSettings(Document):
    """Everything that determines a portfolio run's results."""

    #: Runs from before there were several universes do not name it.
    universe: UniverseKey = UniverseKey.SP500
    stocks: list[Stock]
    start: date
    end: date
    initial_capital: float
    costs: Costs
    #: Slippage of the additional simulations with higher costs.
    higher_slippage_bps: float
    feed: MarketDataFeed
    limits: TradingLimits
    variants: dict[RuleVariant, RuleParameters]
    #: Whether period, feed, capital and costs were the defaults when the run started.
    is_default: bool


class YearReturn(Document):
    year: int
    total_return: float
    #: The run covers only a part of the year.
    is_partial: bool


class PortfolioFigures(Document):
    """The figures of one series. Returns, drawdowns and shares are fractions."""

    total_return: float
    yearly_return: float
    max_drawdown: float
    yearly_volatility: float
    first_half_return: float
    second_half_return: float
    years: list[YearReturn]
    average_positions: float
    average_cash_share: float
    #: Half of all purchases and sales per year, as a share of the average value.
    yearly_turnover: float
    #: Filled orders; skipped ones are not counted.
    orders: int
    total_cost: float


class OrderRecord(Document):
    """One simulated order; without a price it was skipped."""

    day: date
    ticker: str
    side: OrderSide
    quantity: float
    price: float | None
    cost: float
    reason: str


class RankingRow(Document):
    """One stock on a decision day; without a rank its prices were not enough."""

    ticker: str
    rank: int | None
    score: float | None
    trend_passed: bool | None
    confirmation_passed: bool | None
    failed_conditions: list[ConditionKey]
    #: ``None`` for a stock that was neither held nor bought.
    action: Action | None
    reason: str | None


class MonthlyRanking(Document):
    day: date
    positions: int
    rank_limit: int
    stocks: list[RankingRow]
