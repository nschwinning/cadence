"""Pure simulation of a portfolio that trades to target weights.

Sizing and limits follow the live ``AIPortfolioExecutor`` with churn control; the parity test
keeps both in line.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import pairwise
from math import floor

from cadence.ai_portfolio.executor import EQUITY_QTY_PRECISION, MIN_EQUITY_NOTIONAL_USD
from cadence.assets.category import AssetCategory
from cadence.backtests.calendar import trading_days
from cadence.backtests.metrics import Costs
from cadence.broker.models import OrderSide
from cadence.paper_trading.constants import RebalanceCadence
from cadence.portfolio_rules.rules import (
    VARIANTS,
    PortfolioDecision,
    RuleParameters,
    RuleVariant,
    StockReading,
    decide,
    rank_stocks,
)

DailyValues = list[tuple[date, float]]


@dataclass(frozen=True)
class DailyPrices:
    """Split-adjusted opens and closes per stock and day."""

    opens: Mapping[str, Mapping[date, float]]
    closes: Mapping[str, Mapping[date, float]]


@dataclass(frozen=True)
class TradingLimits:
    """The live limits on a rebalance; a drift band or minimum trade of 0 is off."""

    cash_reserve: float
    drift_band: float = 0.0
    min_trade_usd: float = 0.0


@dataclass(frozen=True)
class PlannedOrder:
    ticker: str
    side: OrderSide
    quantity: float
    #: Price per share without slippage.
    price: float

    @property
    def value(self) -> float:
        return self.quantity * self.price


@dataclass(frozen=True)
class OrderPlan:
    sales: list[PlannedOrder]
    purchases: list[PlannedOrder]
    #: Orders for stocks that cannot be traded that day.
    skipped: list[PlannedOrder]


def plan_orders(
    weights: Mapping[str, float],
    holdings: Mapping[str, float],
    cash: float,
    prices: Mapping[str, float],
    *,
    tradable: Collection[str],
    limits: TradingLimits,
    costs: Costs,
) -> OrderPlan:
    """The orders that move ``holdings`` to ``weights``, sized like a live rebalance."""
    value = cash + sum(quantity * prices[ticker] for ticker, quantity in holdings.items())
    base = value * (1 - limits.cash_reserve)
    plan = OrderPlan(sales=[], purchases=[], skipped=[])
    is_sale_missing = False
    for ticker in sorted(holdings.keys() | weights.keys()):
        order = _size(
            ticker, holdings.get(ticker, 0.0), weights.get(ticker, 0.0), prices[ticker], base
        )
        if order is None:
            continue
        is_held_back = _is_held_back(order, holdings, weights, base, limits)
        if is_held_back or ticker not in tradable:
            is_sale_missing |= order.side is OrderSide.SELL
            if not is_held_back:
                plan.skipped.append(order)
        elif order.side is OrderSide.SELL:
            plan.sales.append(order)
        else:
            plan.purchases.append(order)

    sales_value = sum(order.value for order in plan.sales)
    purchase_value = sum(order.value for order in plan.purchases)
    if not plan.purchases:
        return plan
    # High costs could use up more than the cash reserve, and a sale that was held back or
    # skipped does not pay for the purchases sized with it.
    scale = (cash + sales_value * (1 - costs.slippage) * (1 - costs.fee)) / (
        purchase_value * (1 + costs.slippage) * (1 + costs.fee)
    )
    if is_sale_missing:
        free_cash = max(cash - value * limits.cash_reserve, 0.0)
        scale = min(scale, (sales_value + free_cash) / purchase_value)
    if scale >= 1:
        return plan
    return replace(plan, purchases=_scale_down(plan.purchases, scale, limits))


def _size(
    ticker: str, held: float, weight: float, price: float, base: float
) -> PlannedOrder | None:
    target = round(base * weight / price, EQUITY_QTY_PRECISION)
    change = round(target - held, EQUITY_QTY_PRECISION)
    if abs(change) * price < MIN_EQUITY_NOTIONAL_USD:
        return None
    if change > 0:
        return PlannedOrder(ticker, OrderSide.BUY, change, price)
    return PlannedOrder(ticker, OrderSide.SELL, min(-change, held), price)


def _is_held_back(
    order: PlannedOrder,
    holdings: Mapping[str, float],
    weights: Mapping[str, float],
    base: float,
    limits: TradingLimits,
) -> bool:
    """Whether the drift band or the minimum trade stops the order; exits are always made."""
    target = weights.get(order.ticker, 0.0)
    if target == 0:
        return False
    held = holdings.get(order.ticker)
    if held is not None and abs(held * order.price / base - target) < limits.drift_band:
        return True
    return order.value < limits.min_trade_usd


def _scale_down(
    purchases: list[PlannedOrder], scale: float, limits: TradingLimits
) -> list[PlannedOrder]:
    factor = 10**EQUITY_QTY_PRECISION
    minimum = max(MIN_EQUITY_NOTIONAL_USD, limits.min_trade_usd)
    scaled = [
        replace(order, quantity=floor(order.quantity * scale * factor) / factor)
        for order in purchases
    ]
    return [order for order in scaled if order.value >= minimum]


@dataclass(frozen=True)
class SimulatedOrder:
    day: date
    ticker: str
    side: OrderSide
    quantity: float
    #: Price per share with slippage; ``None`` when the order was skipped for lack of a bar.
    price: float | None
    #: Fee and slippage.
    cost: float
    reason: str


@dataclass(frozen=True)
class Targets:
    weights: Mapping[str, float]
    #: Why each stock is bought, kept or sold.
    reasons: Mapping[str, str]


@dataclass(frozen=True)
class PortfolioSimulation:
    #: Portfolio value at each close.
    daily_values: DailyValues
    orders: list[SimulatedOrder]
    average_positions: float
    average_cash_share: float
    #: Value of all purchases and sales.
    traded_value: float
    total_cost: float


def rebalance_days(
    first_day: date, last_day: date, cadence: RebalanceCadence
) -> list[tuple[date, date]]:
    """Each decision day with the trading day on which its orders are filled.

    Decisions follow the last close before the period and the last close of every day, calendar
    week or month.
    """
    return [
        (day, following)
        for index, (day, following) in enumerate(_day_pairs(first_day, last_day))
        if index == 0 or _is_last_of_its_period(day, following, cadence)
    ]


def _day_pairs(first_day: date, last_day: date) -> list[tuple[date, date]]:
    """Every trading day of the period with the trading day before it, which comes first."""
    before = trading_days(first_day - timedelta(days=10), first_day - timedelta(days=1))[-1]
    return list(pairwise([before, *trading_days(first_day, last_day)]))


def _is_last_of_its_period(day: date, following: date, cadence: RebalanceCadence) -> bool:
    match cadence:
        case RebalanceCadence.DAILY:
            return True
        case RebalanceCadence.WEEKLY:
            return day.isocalendar()[:2] != following.isocalendar()[:2]
        case RebalanceCadence.MONTHLY:
            return day.month != following.month


#: The readings of all stocks on one decision day.
Readings = Mapping[str, StockReading]
#: Returns the targets for a decision day from its readings and the held stocks.
Choose = Callable[[date, Readings, Collection[str]], Targets]


class PortfolioSimulator:
    """One portfolio that trades to chosen targets, advanced one trading day at a time."""

    def __init__(
        self,
        prices: DailyPrices,
        first_day: date,
        *,
        cadence: RebalanceCadence,
        capital: float,
        costs: Costs,
        limits: TradingLimits,
        choose: Choose,
    ) -> None:
        self.cadence = cadence
        self._prices = prices
        self._costs = costs
        self._limits = limits
        self._choose = choose
        # The latest close per stock, for its value and for sizing on a day without a bar.
        self._marks = {
            ticker: max((day, close) for day, close in closes.items() if day < first_day)[1]
            for ticker, closes in prices.closes.items()
            if any(day < first_day for day in closes)
        }
        self._cash = capital
        self._holdings: dict[str, float] = {}
        self._targets: Targets | None = None
        self._orders: list[SimulatedOrder] = []
        self._daily_values: DailyValues = []
        self._position_counts: list[int] = []
        self._cash_shares: list[float] = []
        self._traded_value = 0.0

    def decide(self, day: date, readings: Readings) -> None:
        """Choose the targets after the close of ``day``; the next day's open trades to them."""
        self._targets = self._choose(day, readings, self._holdings.keys())

    def advance(self, day: date) -> None:
        """Trade at the open of ``day`` if there was a decision, and value the close."""
        if self._targets is not None:
            self._trade(day, self._targets)
            self._targets = None
        for ticker, closes in self._prices.closes.items():
            if day in closes:
                self._marks[ticker] = closes[day]
        value = self._cash + sum(
            quantity * self._marks[ticker] for ticker, quantity in self._holdings.items()
        )
        self._daily_values.append((day, value))
        self._position_counts.append(len(self._holdings))
        self._cash_shares.append(self._cash / value)

    def result(self) -> PortfolioSimulation:
        return PortfolioSimulation(
            daily_values=self._daily_values,
            orders=self._orders,
            average_positions=sum(self._position_counts) / len(self._position_counts),
            average_cash_share=sum(self._cash_shares) / len(self._cash_shares),
            traded_value=self._traded_value,
            total_cost=sum(order.cost for order in self._orders),
        )

    def _trade(self, day: date, targets: Targets) -> None:
        opens = {
            ticker: series[day] for ticker, series in self._prices.opens.items() if day in series
        }
        plan = plan_orders(
            targets.weights,
            self._holdings,
            self._cash,
            {**self._marks, **opens},
            tradable=opens.keys(),
            limits=self._limits,
            costs=self._costs,
        )
        for order in [*plan.sales, *plan.purchases]:
            fill = _fill(order, day, self._costs, targets.reasons[order.ticker])
            self._orders.append(fill)
            self._traded_value += order.value
            if order.side is OrderSide.BUY:
                self._cash -= order.value + fill.cost
                quantity = self._holdings.get(order.ticker, 0.0) + order.quantity
            else:
                self._cash += order.value - fill.cost
                quantity = self._holdings[order.ticker] - order.quantity
            self._holdings[order.ticker] = round(quantity, EQUITY_QTY_PRECISION)
            if self._holdings[order.ticker] <= 0:
                del self._holdings[order.ticker]
        self._orders += [
            SimulatedOrder(
                day=day,
                ticker=order.ticker,
                side=order.side,
                quantity=order.quantity,
                price=None,
                cost=0.0,
                reason=f"skipped, no price that day ({targets.reasons[order.ticker]})",
            )
            for order in plan.skipped
        ]


def _fill(order: PlannedOrder, day: date, costs: Costs, reason: str) -> SimulatedOrder:
    direction = 1 if order.side is OrderSide.BUY else -1
    price = order.price * (1 + direction * costs.slippage)
    return SimulatedOrder(
        day=day,
        ticker=order.ticker,
        side=order.side,
        quantity=order.quantity,
        price=price,
        cost=order.quantity * (order.price * costs.slippage + price * costs.fee),
        reason=reason,
    )


def simulate_together(
    simulators: Collection[PortfolioSimulator],
    first_day: date,
    last_day: date,
    read: Callable[[date], Readings],
) -> None:
    """Advance all ``simulators`` through the period.

    ``read`` is called once per decision day, and its result is dropped after the decisions:
    the readings of all days would need too much memory.
    """
    decision_days = {
        cadence: {day for day, _ in rebalance_days(first_day, last_day, cadence)}
        for cadence in {simulator.cadence for simulator in simulators}
    }
    for day, following in _day_pairs(first_day, last_day):
        deciding = [item for item in simulators if day in decision_days[item.cadence]]
        if deciding:
            readings = read(day)
            for simulator in deciding:
                simulator.decide(day, readings)
            del readings
        for simulator in simulators:
            simulator.advance(following)


def follow_rules(
    parameters: RuleParameters,
    tickers: Collection[str],
    record: Callable[[date, PortfolioDecision], None] = lambda day, decision: None,
) -> Choose:
    """Follow the portfolio rules over ``tickers``; ``record`` receives every decision."""
    eligible = dict.fromkeys(tickers, AssetCategory.STOCK)

    def choose(day: date, readings: Readings, held: Collection[str]) -> Targets:
        decision = decide(readings, parameters, eligible=eligible, held=held)
        record(day, decision)
        return Targets(
            weights=decision.weights,
            reasons={item.ticker: item.reason for item in decision.decisions},
        )

    return choose


def equal_weights(tickers: Collection[str]) -> Choose:
    """Hold every rankable stock with the same weight."""
    lookback_days = VARIANTS[RuleVariant.MAIN].lookback_days

    def choose(day: date, readings: Readings, held: Collection[str]) -> Targets:
        ranking = rank_stocks(readings, tickers, lookback_days)
        reasons = dict.fromkeys(held, "no longer rankable")
        reasons |= {stock.ticker: "equal weight of all rankable stocks" for stock in ranking}
        return Targets(
            weights={stock.ticker: 1 / len(ranking) for stock in ranking}, reasons=reasons
        )

    return choose


def hold(ticker: str) -> Choose:
    targets = Targets(weights={ticker: 1.0}, reasons={ticker: "bought once and held"})
    return lambda day, readings, held: targets
