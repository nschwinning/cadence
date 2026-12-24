"""Pure monthly simulation of a portfolio that trades to target weights.

Sizing and limits follow the live ``AIPortfolioExecutor`` with churn control; the parity test
keeps both in line.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, replace
from datetime import date, timedelta
from itertools import pairwise
from math import floor, inf

from cadence.ai_portfolio.executor import EQUITY_QTY_PRECISION, MIN_EQUITY_NOTIONAL_USD
from cadence.assets.category import AssetCategory
from cadence.backtests.calendar import trading_days
from cadence.backtests.metrics import Costs
from cadence.broker.models import OrderSide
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


def rebalance_days(first_day: date, last_day: date) -> list[tuple[date, date]]:
    """Each decision day with the trading day on which its orders are filled.

    Decisions follow the last close before the period and the last close of every month.
    """
    before = trading_days(first_day - timedelta(days=10), first_day - timedelta(days=1))[-1]
    days = [before, *trading_days(first_day, last_day)]
    return [
        (day, following)
        for day, following in pairwise(days)
        if day == before or day.month != following.month
    ]


def simulate_portfolio(
    prices: DailyPrices,
    first_day: date,
    last_day: date,
    *,
    capital: float,
    costs: Costs,
    limits: TradingLimits,
    choose: Callable[[date, Collection[str]], Targets],
) -> PortfolioSimulation:
    """Trade to the targets that ``choose`` returns for each decision day and the held stocks."""
    decision_days = {
        following: day for day, following in rebalance_days(first_day, last_day)
    }
    # The latest close per stock, for its value and for sizing on a day without a bar.
    marks = {
        ticker: max((day, close) for day, close in closes.items() if day < first_day)[1]
        for ticker, closes in prices.closes.items()
        if any(day < first_day for day in closes)
    }
    cash = capital
    holdings: dict[str, float] = {}
    orders: list[SimulatedOrder] = []
    daily_values: DailyValues = []
    position_counts: list[int] = []
    cash_shares: list[float] = []
    traded_value = 0.0

    for day in trading_days(first_day, last_day):
        decision_day = decision_days.get(day)
        if decision_day is not None:
            targets = choose(decision_day, holdings.keys())
            opens = {
                ticker: series[day] for ticker, series in prices.opens.items() if day in series
            }
            plan = plan_orders(
                targets.weights,
                holdings,
                cash,
                {**marks, **opens},
                tradable=opens.keys(),
                limits=limits,
                costs=costs,
            )
            for order in [*plan.sales, *plan.purchases]:
                fill = _fill(order, day, costs, targets.reasons[order.ticker])
                orders.append(fill)
                traded_value += order.value
                if order.side is OrderSide.BUY:
                    cash -= order.value + fill.cost
                    quantity = holdings.get(order.ticker, 0.0) + order.quantity
                else:
                    cash += order.value - fill.cost
                    quantity = holdings[order.ticker] - order.quantity
                holdings[order.ticker] = round(quantity, EQUITY_QTY_PRECISION)
                if holdings[order.ticker] <= 0:
                    del holdings[order.ticker]
            orders += [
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

        for ticker, closes in prices.closes.items():
            if day in closes:
                marks[ticker] = closes[day]
        value = cash + sum(quantity * marks[ticker] for ticker, quantity in holdings.items())
        daily_values.append((day, value))
        position_counts.append(len(holdings))
        cash_shares.append(cash / value)

    return PortfolioSimulation(
        daily_values=daily_values,
        orders=orders,
        average_positions=sum(position_counts) / len(position_counts),
        average_cash_share=sum(cash_shares) / len(cash_shares),
        traded_value=traded_value,
        total_cost=sum(order.cost for order in orders),
    )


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


@dataclass(frozen=True)
class RulesSimulation:
    simulation: PortfolioSimulation
    decisions: list[tuple[date, PortfolioDecision]]


#: The readings of every decision day, shared by all simulations of a run.
Readings = Mapping[date, Mapping[str, StockReading]]


def simulate_rules(
    prices: DailyPrices,
    readings: Readings,
    parameters: RuleParameters,
    first_day: date,
    last_day: date,
    *,
    capital: float,
    costs: Costs,
    limits: TradingLimits,
) -> RulesSimulation:
    """Follow the portfolio rules over the stocks of ``prices``."""
    eligible = dict.fromkeys(prices.closes, AssetCategory.STOCK)
    decisions: list[tuple[date, PortfolioDecision]] = []

    def choose(day: date, held: Collection[str]) -> Targets:
        decision = decide(readings[day], parameters, eligible=eligible, held=held)
        decisions.append((day, decision))
        return Targets(
            weights=decision.weights,
            reasons={item.ticker: item.reason for item in decision.decisions},
        )

    simulation = simulate_portfolio(
        prices,
        first_day,
        last_day,
        capital=capital,
        costs=costs,
        limits=limits,
        choose=choose,
    )
    return RulesSimulation(simulation=simulation, decisions=decisions)


def simulate_equal_weight(
    prices: DailyPrices,
    readings: Readings,
    first_day: date,
    last_day: date,
    *,
    capital: float,
    costs: Costs,
    cash_reserve: float,
) -> PortfolioSimulation:
    """Hold every rankable stock with the same weight, rebalanced on the same days.

    Without a drift band and a minimum trade, because the many small positions could never
    reach them.
    """
    lookback_days = VARIANTS[RuleVariant.MAIN].lookback_days

    def choose(day: date, held: Collection[str]) -> Targets:
        ranking = rank_stocks(readings[day], prices.closes.keys(), lookback_days)
        reasons = dict.fromkeys(held, "no longer rankable")
        reasons |= {stock.ticker: "equal weight of all rankable stocks" for stock in ranking}
        return Targets(
            weights={stock.ticker: 1 / len(ranking) for stock in ranking}, reasons=reasons
        )

    return simulate_portfolio(
        prices,
        first_day,
        last_day,
        capital=capital,
        costs=costs,
        limits=TradingLimits(cash_reserve=cash_reserve),
        choose=choose,
    )


def simulate_holding(
    prices: DailyPrices,
    ticker: str,
    first_day: date,
    last_day: date,
    *,
    capital: float,
    costs: Costs,
) -> PortfolioSimulation:
    """Buy one stock on the first day and hold it."""
    targets = Targets(weights={ticker: 1.0}, reasons={ticker: "bought once and held"})
    return simulate_portfolio(
        prices,
        first_day,
        last_day,
        capital=capital,
        costs=costs,
        # An endless drift band keeps the position as it was bought.
        limits=TradingLimits(cash_reserve=0.0, drift_band=inf),
        choose=lambda day, held: targets,
    )
