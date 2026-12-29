"""Rules-based portfolios: build, scheduled rebalance, recorded decisions and shared features."""

from __future__ import annotations

import uuid
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from tests.fakes import FakeClients
from tests.portfolio_backtest_fixtures import simulate_rules
from tests.rules_portfolio_fixtures import (
    BUILD_URL,
    DAYS,
    DECISION_DAY,
    RUN_DATE,
    STOCKS,
    RulesPortfolios,
    add_watchlist_stock,
    broken,
    default_closes,
    rising,
    rules,  # noqa: F401  (fixture)
    stocks_by_ticker,
)

from cadence.accounts.models import LEGACY_OWNER_ID
from cadence.ai_portfolio import snapshots
from cadence.ai_portfolio.flows import rebalance
from cadence.ai_portfolio.models import AIPortfolioEvent
from cadence.ai_portfolio.params import AIBuildParams
from cadence.assets.models import Asset
from cadence.backtests.calendar import trading_days
from cadence.backtests.metrics import Costs
from cadence.backtests.portfolio_simulator import (
    DailyPrices,
    TradingLimits,
)
from cadence.broker import stub
from cadence.config import settings
from cadence.credentials.service import AlpacaKeys, KeySet
from cadence.orders.models import BrokerOrder
from cadence.paper_trading.constants import RebalanceCadence, schedule_mode_to_cadence
from cadence.portfolio_rules.rules import VARIANTS, RuleVariant
from cadence.savings_plans import service as savings_service
from cadence.savings_plans.schedule import today_et
from cadence.strategy_bots.constants import MarketDataFeed

BOTH_VERSIONS = pytest.mark.parametrize("version", ["with_indicators", "without_indicators"])
KEYS = {"with_indicators": "technical_rules", "without_indicators": "ranking_rules"}
TOP_FIVE = {"S00", "S01", "S02", "S03", "S04"}


def _count(db: Session, model: Any) -> int:
    return db.execute(select(func.count()).select_from(model)).scalar_one()


# --- Build --------------------------------------------------------------------------


@pytest.mark.parametrize("live_money", [False, True])
def test_build_is_not_found_while_not_offered(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    live_money: bool,
) -> None:
    monkeypatch.setattr(settings, "RULES_PORTFOLIOS_ENABLED", live_money)
    monkeypatch.setattr(settings, "ALPACA_PAPER", not live_money)
    monkeypatch.setattr(settings, "ALPACA_STUB", not live_money)

    assert client.post(BUILD_URL, json={}).status_code == 404
    assert _count(db_session, AIPortfolioEvent) == 0


def test_build_defaults(rules: RulesPortfolios) -> None:  # noqa: F811
    row = rules.row(rules.build())

    assert row.strategy_key == "technical_rules"
    assert row.allocated_capital == 10_000
    assert row.benchmark == "SP500"
    assert row.model is None
    assert row.stop_loss_enabled is False
    assert row.churn_control_enabled is True
    assert (row.churn_min_trade_usd, row.churn_drift_band_pct) == (100, 0.02)
    assert row.churn_min_holding_days == 0
    assert row.session_metadata is not None
    assert row.session_metadata["asset_types"] == "stocks"
    assert schedule_mode_to_cadence(row.schedule_mode) is RebalanceCadence.MONTHLY
    assert rules.held(str(row.id)) == {}


@BOTH_VERSIONS
def test_build_stores_the_chosen_rule_version(rules: RulesPortfolios, version: str) -> None:  # noqa: F811
    session_id = rules.build(rule_version=version)

    items = rules.client.get("/api/v1/paper-trading/sessions").json()["items"]
    [item] = [item for item in items if item["id"] == session_id]
    assert (item["strategy_key"], item["model"]) == (KEYS[version], None)


@pytest.mark.parametrize("schedule", ["daily", "weekly", "monthly"])
def test_build_reports_the_chosen_schedule(rules: RulesPortfolios, schedule: str) -> None:  # noqa: F811
    session_id = rules.build(rebalance_cadence=schedule)

    [session] = rules.client.get("/api/v1/paper-trading/sessions").json()["items"]
    assert session["id"] == session_id
    assert session["rebalance_cadence"] == schedule
    assert session["churn_min_holding_days"] == 0


@pytest.mark.parametrize(
    ("options", "stored"), [({}, False), ({"include_watchlist": True}, True)]
)
def test_build_stores_whether_the_watchlist_is_included(
    rules: RulesPortfolios, options: dict[str, Any], stored: bool  # noqa: F811
) -> None:
    session_id = rules.build(**options)

    [session] = rules.client.get("/api/v1/paper-trading/sessions").json()["items"]
    assert (session["id"], session["include_watchlist"]) == (session_id, stored)


def test_unknown_schedule_is_refused(rules: RulesPortfolios) -> None:  # noqa: F811
    assert rules.client.post(BUILD_URL, json={"rebalance_cadence": "hourly"}).status_code == 422
    assert _count(rules.db, AIPortfolioEvent) == 0


def test_too_little_capital_names_the_minimum(rules: RulesPortfolios) -> None:  # noqa: F811
    response = rules.client.post(BUILD_URL, json={"allocated_capital": 1_000})

    assert response.status_code == 422
    assert "5000" in response.text
    assert _count(rules.db, AIPortfolioEvent) == 0


@pytest.mark.parametrize(
    "option",
    [{"model": "gpt-6-luna"}, {"trend_enabled": True}, {"asset_types": "both"}],
)
def test_ai_options_are_refused(rules: RulesPortfolios, option: dict[str, Any]) -> None:  # noqa: F811
    assert rules.client.post(BUILD_URL, json=option).status_code == 422
    assert _count(rules.db, AIPortfolioEvent) == 0


def test_build_needs_alpaca_keys(
    rules: RulesPortfolios, fake_clients: FakeClients  # noqa: F811
) -> None:
    fake_clients.keys[LEGACY_OWNER_ID] = KeySet(owner=LEGACY_OWNER_ID)

    response = rules.client.post(BUILD_URL, json={})

    assert response.status_code == 409
    assert response.json()["missing"] == ["alpaca"]


def test_owner_without_an_ai_key_builds_and_rebalances(
    rules: RulesPortfolios, fake_clients: FakeClients  # noqa: F811
) -> None:
    fake_clients.keys[LEGACY_OWNER_ID] = KeySet(
        owner=LEGACY_OWNER_ID, alpaca=AlpacaKeys(key_id="PK", secret="s")
    )
    fake_clients.brokers[LEGACY_OWNER_ID] = rules.broker

    session_id = rules.build()

    assert rules.rebalance(session_id)["event"]["status"] == "succeeded"
    assert set(rules.held(session_id)) == TOP_FIVE


def test_build_request_stored_before_the_choice_stays_ai() -> None:
    params = AIBuildParams.from_payload({"allocated_capital": 50_000, "model": "gpt-6-luna"})

    assert params.strategy_key == "ai_buy_hold"


# --- Prices -------------------------------------------------------------------------


def test_uses_a_year_of_sip_closes_up_to_the_last_completed_day(rules: RulesPortfolios) -> None:  # noqa: F811
    run = rules.rebalance(rules.build())

    [(feed, first, last)] = rules.bars.requests
    assert (feed, last) == (MarketDataFeed.SIP, DECISION_DAY)
    assert len(trading_days(first, last)) >= 258
    assert run["event"]["result_payload"]["decision_day"] == "2026-02-27"


def test_split_adjusted_flat_stock_scores_zero_without_a_jump(rules: RulesPortfolios) -> None:  # noqa: F811
    # 400 USD before a 4-for-1 split three months ago is 100 USD in adjusted closes.
    rules.bars.closes["S05"] = dict.fromkeys(DAYS, 100.0)

    stock = stocks_by_ticker(rules.rebalance(rules.build()))["S05"]

    assert stock["score"] == 0
    [close] = [item for item in stock["conditions"] if item["key"] == "close_above_sma200"]
    assert (close["value"], close["reference"]) == (100, 100)


def test_failed_download_places_no_order_and_stays_due(rules: RulesPortfolios) -> None:  # noqa: F811
    session_id = rules.build()
    rules.bars.error = ConnectionError("Alpaca is down")

    assert rules.cron("ai-portfolio/rebalance-daily")["session_ids"] == [session_id]

    [event] = rules.client.get(
        "/api/v1/ai-portfolio/runs", params={"event_type": "rebalance"}
    ).json()["items"]
    assert event["status"] == "failed"
    assert "prices for the rules could not be loaded (Alpaca is down)" in event["error"]
    assert rules.run(event["id"])["rules_based"] is True
    assert _count(rules.db, BrokerOrder) == 0

    rules.bars.error = None
    assert rules.cron("ai-portfolio/rebalance-daily")["session_ids"] == [session_id]
    assert set(rules.held(session_id)) == TOP_FIVE


def test_too_few_rankable_stocks_place_no_order(rules: RulesPortfolios) -> None:  # noqa: F811
    for ticker in STOCKS[:3]:
        del rules.bars.closes[ticker]
    session_id = rules.build()

    event = rules.rebalance(session_id)["event"]

    assert event["status"] == "failed"
    assert "Only 9 of 12 eligible universe stocks have enough prices up to 2026-02-27" in event["error"]
    assert _count(rules.db, BrokerOrder) == 0


def test_ten_of_twelve_rankable_stocks_are_enough(rules: RulesPortfolios) -> None:  # noqa: F811
    for ticker in STOCKS[:2]:
        del rules.bars.closes[ticker]
    session_id = rules.build()

    assert rules.rebalance(session_id)["event"]["status"] == "succeeded"
    assert set(rules.held(session_id)) == {"S02", "S03", "S04", "S05", "S06"}


# --- Rebalance ----------------------------------------------------------------------


@BOTH_VERSIONS
def test_first_rebalance_buys_the_best_ranked_stocks_without_ai(
    rules: RulesPortfolios, version: str  # noqa: F811
) -> None:
    session_id = rules.build(rule_version=version)

    run = rules.rebalance(session_id)

    assert set(rules.held(session_id)) == TOP_FIVE
    payload = run["event"]["result_payload"]
    assert payload["rule_version"] == version
    assert (payload["positions"], payload["rank_limit"]) == (5, 10)
    assert (payload["eligible_stocks"], payload["ranked_stocks"]) == (12, 12)
    assert {stock["weight"] for stock in payload["stocks"][:5]} == {0.2}
    assert run["event"]["model"] is None
    assert run["rules_based"] is True
    stats = rules.db.get_one(AIPortfolioEvent, uuid.UUID(run["event"]["id"])).run_stats
    assert stats is not None
    assert not [key for key in stats if "token" in key or "cost" in key]
    assert rules.agent.rebalance_calls == []
    assert _count(rules.db, Asset) == len(STOCKS)


def test_nothing_passes_and_the_portfolio_stays_in_cash_until_next_month(
    rules: RulesPortfolios,  # noqa: F811
) -> None:
    rules.bars.closes = {ticker: broken(12 - i) for i, ticker in enumerate(STOCKS)}
    session_id = rules.build()

    rules.cron("ai-portfolio/rebalance-daily")

    [event] = rules.client.get(
        "/api/v1/ai-portfolio/runs", params={"event_type": "rebalance"}
    ).json()["items"]
    assert event["status"] == "succeeded"
    assert _count(rules.db, BrokerOrder) == 0
    assert rules.cron("ai-portfolio/rebalance-daily")["skipped_not_due"] == [session_id]


def test_only_the_version_without_indicators_buys_a_stock_in_a_downtrend(
    rules: RulesPortfolios,  # noqa: F811
) -> None:
    rules.bars.closes["S00"] = broken(12)
    with_indicators = rules.build(rule_version="with_indicators")
    without_indicators = rules.build(rule_version="without_indicators")

    rules.rebalance(with_indicators)
    rules.rebalance(without_indicators)

    assert set(rules.held(with_indicators)) == {"S01", "S02", "S03", "S04", "S05"}
    assert set(rules.held(without_indicators)) == TOP_FIVE


def test_sale_because_of_a_broken_trend_states_condition_and_rank(
    rules: RulesPortfolios,  # noqa: F811
) -> None:
    session_id = rules.build(churn_min_holding_days=0)
    rules.rebalance(session_id)
    rules.bars.closes["S02"] = broken(10)

    run = rules.rebalance(session_id)

    assert set(rules.held(session_id)) == {"S00", "S01", "S03", "S04", "S05"}
    stocks = stocks_by_ticker(run)
    sold = stocks["S02"]
    assert (sold["action"], sold["rank"], sold["weight"]) == ("sold", 3, 0)
    assert sold["trend_passed"] is False
    assert sold["reason"].startswith("close 50.00 is not above SMA200 ")
    assert sold["reason"].endswith("rank 3, limit 10")
    [close] = [item for item in sold["conditions"] if item["key"] == "close_above_sma200"]
    assert close["passed"] is False
    assert close["value"] == 50 < close["reference"]
    assert (stocks["S00"]["action"], stocks["S00"]["weight"]) == ("kept", 0.2)
    assert stocks["S05"]["action"] == "bought"
    assert stocks["S11"]["action"] is None


@BOTH_VERSIONS
def test_sale_because_of_the_rank_states_rank_and_limit(
    rules: RulesPortfolios, version: str  # noqa: F811
) -> None:
    session_id = rules.build(rule_version=version, churn_min_holding_days=0)
    rules.rebalance(session_id)
    rules.bars.closes["S00"] = rising(0.5)

    sold = stocks_by_ticker(rules.rebalance(session_id))["S00"]

    assert (sold["action"], sold["rank"], sold["trend_passed"]) == ("sold", 12, True)
    assert sold["reason"] == "rank is beyond the limit; rank 12, limit 10"
    assert "S00" not in rules.held(session_id)


def test_churn_control_holds_back_the_sale_of_a_new_position(rules: RulesPortfolios) -> None:  # noqa: F811
    session_id = rules.build(churn_min_holding_days=5)
    rules.rebalance(session_id)
    rules.bars.closes["S02"] = broken(10)

    run = rules.rebalance(session_id)

    assert "S02" in rules.held(session_id)
    holds = {(hold["ticker"], hold["side"], hold["rule"]) for hold in run["event"]["churn_holds"]}
    assert ("S02", "sell", "min_holding_period") in holds


@BOTH_VERSIONS
def test_stopped_stock_is_replaced_by_the_next_best(rules: RulesPortfolios, version: str) -> None:  # noqa: F811
    session_id = rules.build(rule_version=version, stop_loss_enabled=True, stop_loss_pct=0.15)
    rules.rebalance(session_id)
    rules.broker.set_overrides({"S01": 1.0})
    assert rules.cron("ai-portfolio/scan-stop-losses")["positions_stopped"] == 1
    assert "S01" not in rules.held(session_id)

    rules.rebalance(session_id)

    assert set(rules.held(session_id)) == {"S00", "S02", "S03", "S04", "S05"}


def test_monthly_portfolio_rebalances_on_the_first_trading_day_of_a_month(
    rules: RulesPortfolios,  # noqa: F811
) -> None:
    session_id = rules.build(rebalance_cadence="monthly")

    rules.daily_cron_on(date(2026, 2, 26))
    same_month = rules.daily_cron_on(date(2026, 2, 27))
    rules.daily_cron_on(date(2026, 3, 2))

    assert same_month["skipped_not_due"] == [session_id]
    assert rules.decision_days(session_id) == ["2026-02-25", "2026-02-27"]


def test_weekly_portfolio_rebalances_on_tuesday_after_a_monday_holiday(
    rules: RulesPortfolios,  # noqa: F811
) -> None:
    session_id = rules.build(rebalance_cadence="weekly")

    rules.daily_cron_on(date(2026, 2, 9))
    for day in range(10, 14):
        assert rules.daily_cron_on(date(2026, 2, day))["skipped_not_due"] == [session_id]
    # Monday, 16 February is Presidents' Day.
    rules.daily_cron_on(date(2026, 2, 17))

    assert rules.decision_days(session_id) == ["2026-02-06", "2026-02-13"]


def test_daily_portfolio_rebalances_every_trading_day(rules: RulesPortfolios) -> None:  # noqa: F811
    session_id = rules.build(rebalance_cadence="daily")

    rules.daily_cron_on(date(2026, 2, 26))
    rules.daily_cron_on(date(2026, 2, 27))

    assert rules.decision_days(session_id) == ["2026-02-25", "2026-02-26"]


def test_daily_portfolio_sells_a_stock_that_lost_its_trend_the_day_after_buying(
    rules: RulesPortfolios,  # noqa: F811
) -> None:
    rules.bars.closes["S02"] = broken(10)
    session_id = rules.build(rebalance_cadence="daily")

    # The price of S02 halves on 12 February, after that day's rebalance.
    rules.daily_cron_on(date(2026, 2, 12))
    assert "S02" in rules.held(session_id)
    rules.daily_cron_on(date(2026, 2, 13))

    assert "S02" not in rules.held(session_id)


def test_weekend_crypto_rebalance_skips_rules_portfolios(rules: RulesPortfolios) -> None:  # noqa: F811
    session_id = rules.build(rebalance_cadence="daily")

    body = rules.cron("ai-portfolio/rebalance-crypto-daily")

    assert (body["session_ids"], body["skipped_not_crypto_scope"]) == ([], [session_id])
    assert _count(rules.db, BrokerOrder) == 0


# --- Watchlist ----------------------------------------------------------------------


def test_young_watchlist_stock_is_bought_only_with_the_option(rules: RulesPortfolios) -> None:  # noqa: F811
    add_watchlist_stock(rules, "NEW", failed="history")
    with_watchlist = rules.build(include_watchlist=True)
    without_watchlist = rules.build()

    run = rules.rebalance(with_watchlist)
    other_run = rules.rebalance(without_watchlist)

    assert "NEW" in rules.held(with_watchlist)
    assert stocks_by_ticker(run)["NEW"]["rank"] == 1
    assert run["event"]["result_payload"]["ranked_stocks"] == 13
    assert set(rules.held(without_watchlist)) == TOP_FIVE
    assert "NEW" not in stocks_by_ticker(other_run)


@pytest.mark.parametrize("failed", ["price", "avg_daily_turnover", "market_cap"])
def test_watchlist_stock_failing_another_criterion_is_not_ranked(
    rules: RulesPortfolios, failed: str  # noqa: F811
) -> None:
    add_watchlist_stock(rules, "WEAK", failed=failed)

    run = rules.rebalance(rules.build(include_watchlist=True))

    assert "WEAK" not in stocks_by_ticker(run)


def test_young_universe_stock_is_ranked_only_with_the_option(rules: RulesPortfolios) -> None:  # noqa: F811
    add_watchlist_stock(rules, "YOUNG", failed="history", membership="universe")

    run = rules.rebalance(rules.build(include_watchlist=True))
    other_run = rules.rebalance(rules.build())

    assert stocks_by_ticker(run)["YOUNG"]["rank"] == 1
    assert "YOUNG" not in stocks_by_ticker(other_run)


def test_universe_stock_failing_another_criterion_is_not_ranked(rules: RulesPortfolios) -> None:  # noqa: F811
    add_watchlist_stock(rules, "WEAK", failed="market_cap", membership="universe")

    run = rules.rebalance(rules.build(include_watchlist=True))

    assert "WEAK" not in stocks_by_ticker(run)


def test_young_stock_that_moved_to_the_universe_is_kept(rules: RulesPortfolios) -> None:  # noqa: F811
    asset = add_watchlist_stock(rules, "NEW", failed="history")
    session_id = rules.build(include_watchlist=True)
    rules.rebalance(session_id)
    assert "NEW" in rules.held(session_id)
    asset.membership = "universe"
    rules.db.flush()

    run = rules.rebalance(session_id)

    assert stocks_by_ticker(run)["NEW"]["rank"] == 1
    assert "NEW" in rules.held(session_id)


def test_stock_removed_from_the_watchlist_is_sold(rules: RulesPortfolios) -> None:  # noqa: F811
    asset = add_watchlist_stock(rules, "NEW")
    session_id = rules.build(include_watchlist=True)
    rules.rebalance(session_id)
    assert "NEW" in rules.held(session_id)
    rules.db.delete(asset)
    rules.db.flush()

    sold = stocks_by_ticker(rules.rebalance(session_id))["NEW"]

    assert (sold["action"], sold["reason"]) == ("sold", "no longer an eligible stock")
    assert "NEW" not in rules.held(session_id)


def test_watchlist_stocks_without_prices_do_not_stop_a_rebalance(rules: RulesPortfolios) -> None:  # noqa: F811
    for number in range(12):
        add_watchlist_stock(rules, f"W{number:02}")
        del rules.bars.closes[f"W{number:02}"]
    session_id = rules.build(include_watchlist=True)

    assert rules.rebalance(session_id)["event"]["status"] == "succeeded"
    assert set(rules.held(session_id)) == TOP_FIVE


def test_watchlist_prices_do_not_hide_missing_universe_prices(rules: RulesPortfolios) -> None:  # noqa: F811
    for number in range(12):
        add_watchlist_stock(rules, f"W{number:02}")
    for ticker in STOCKS[:3]:
        del rules.bars.closes[ticker]

    event = rules.rebalance(rules.build(include_watchlist=True))["event"]

    assert event["status"] == "failed"
    assert "Only 9 of 12 eligible universe stocks have enough prices" in event["error"]
    assert _count(rules.db, BrokerOrder) == 0


# --- Live and backtest --------------------------------------------------------------


@BOTH_VERSIONS
@pytest.mark.parametrize("schedule", list(RebalanceCadence))
def test_live_orders_match_the_backtest(
    rules: RulesPortfolios,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    version: str,
    schedule: RebalanceCadence,
) -> None:
    first_day = date(2026, 2, 2)
    # In February S01 loses its trend, S02 falls to the last rank and S03 gains weight.
    closes = default_closes()
    closes["S01"] = broken(11)
    closes["S02"] |= {day: 60.0 for day in DAYS if day >= date(2026, 1, 5)}
    closes["S03"] |= {day: closes["S03"][day] * 2 for day in DAYS if day > first_day}
    rules.bars.closes = closes
    prices = DailyPrices(opens=closes, closes=closes)
    variant = {
        "with_indicators": RuleVariant.MAIN,
        "without_indicators": RuleVariant.WITHOUT_INDICATORS,
    }[version]
    backtest = simulate_rules(
        prices,
        VARIANTS[variant],
        first_day,
        RUN_DATE,
        history=DAYS,
        cadence=schedule,
        capital=10_000.0,
        costs=Costs(fee_bps=0, slippage_bps=0),
        limits=TradingLimits(cash_reserve=0.015, drift_band=0.02, min_trade_usd=100.0),
    )
    monkeypatch.setattr(settings, "REBALANCE_CASH_BUFFER_PCT", 0.015)
    session_id = rules.build(rule_version=version, rebalance_cadence=schedule.value)
    expected_runs = {"daily": 20, "weekly": 5, "monthly": 2}[schedule]
    assert len(backtest.decisions) == expected_runs

    days_with_orders = 0
    for decision_day, decision in backtest.decisions:
        day = next(day for day in DAYS if day > decision_day)
        monkeypatch.setattr(rebalance, "_run_date", lambda day=day: day)
        monkeypatch.setattr(
            stub, "_deterministic_price", lambda symbol, day=day: closes[symbol][day]
        )
        run = rules.rebalance(session_id)

        recorded = {
            ticker: stock["weight"]
            for ticker, stock in stocks_by_ticker(run).items()
            if stock["weight"]
        }
        assert recorded == pytest.approx(dict(decision.weights))
        live = {
            (item["ticker"], "buy" if item["side"] == "long" else "sell"): float(item["shares"])
            for item in run["event"]["actions_taken"]
        }
        simulated = {
            (order.ticker, order.side.value): order.quantity
            for order in backtest.simulation.orders
            if order.day == day
        }
        days_with_orders += bool(live)
        # Live orders are rounded to six decimals, which adds up over the runs.
        assert live == pytest.approx(simulated, abs=1e-4)
    assert days_with_orders >= 2


# --- Shared features ----------------------------------------------------------------


@BOTH_VERSIONS
def test_shared_portfolio_features(rules: RulesPortfolios, version: str) -> None:  # noqa: F811
    session_id = rules.build(
        rule_version=version,
        stop_loss_enabled=True,
        savings_plan={"amount": 50, "frequency": "monthly", "day_of_month": 1},
    )
    plan = savings_service.get_plan(rules.db, uuid.UUID(session_id))
    plan.next_payment_date = today_et() - timedelta(days=1)
    rules.db.flush()

    assert rules.cron("ai-portfolio/rebalance-daily")["session_ids"] == [session_id]
    assert rules.cron("ai-portfolio/scan-stop-losses")["positions_stopped"] == 0
    assert rules.cron("savings-plans/book-due")["payments_booked"] == 1
    assert rules.row(session_id).allocated_capital == 10_050

    rules.broker.set_overrides({"S00": 1.0})
    assert rules.cron("ai-portfolio/scan-stop-losses")["positions_stopped"] == 1

    closed = rules.client.post(f"/api/v1/ai-portfolio/sessions/{session_id}/close")
    assert closed.status_code == 200
    assert closed.json()["event"]["status"] == "succeeded"
    assert rules.held(session_id) == {}
    assert rules.row(session_id).status == "stopped"


@BOTH_VERSIONS
def test_daily_value_snapshot_includes_rules_portfolios(
    rules: RulesPortfolios, monkeypatch: pytest.MonkeyPatch, version: str  # noqa: F811
) -> None:
    session_id = rules.build(rule_version=version)
    rules.rebalance(session_id)
    monkeypatch.setattr(snapshots, "_today", lambda: RUN_DATE)

    assert rules.cron("ai-portfolio/snapshot-daily")["session_ids"] == [session_id]


def test_existing_portfolio_stays_managed_after_the_switch_is_turned_off(
    rules: RulesPortfolios, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    session_id = rules.build()
    monkeypatch.setattr(settings, "RULES_PORTFOLIOS_ENABLED", False)
    monkeypatch.setattr(snapshots, "_today", lambda: RUN_DATE)

    assert rules.client.post(BUILD_URL, json={}).status_code == 404
    assert rules.cron("ai-portfolio/rebalance-daily")["session_ids"] == [session_id]
    assert set(rules.held(session_id)) == TOP_FIVE
    assert rules.cron("ai-portfolio/snapshot-daily")["session_ids"] == [session_id]
    closed = rules.client.post(f"/api/v1/ai-portfolio/sessions/{session_id}/close")
    assert closed.status_code == 200
    assert rules.held(session_id) == {}


# --- No AI model --------------------------------------------------------------------


def test_model_and_scope_cannot_be_changed(rules: RulesPortfolios) -> None:  # noqa: F811
    session_id = rules.build()
    url = f"/api/v1/paper-trading/sessions/{session_id}"

    model = rules.client.put(f"{url}/model", json={"model": "gpt-6-luna"})
    scope = rules.client.put(f"{url}/scope", json={"asset_types": "both"})

    assert (model.status_code, scope.status_code) == (422, 422)
    assert "use no AI model" in model.text
    assert "hold stocks only" in scope.text
    row = rules.row(session_id)
    assert row.model is None
    assert row.session_metadata is not None
    assert row.session_metadata["asset_types"] == "stocks"


def test_model_migration_ignores_rules_portfolios(rules: RulesPortfolios) -> None:  # noqa: F811
    session_id = rules.build()

    response = rules.client.post(
        "/api/v1/paper-trading/models/migrate",
        json={"from_model": "gpt-5-mini", "to_model": "gpt-6-luna"},
    )

    assert response.json()["migrated_session_ids"] == []
    assert rules.row(session_id).model is None


def test_dashboard_lists_a_failing_rules_portfolio_without_a_model(
    rules: RulesPortfolios,  # noqa: F811
) -> None:
    session_id = rules.build()
    rules.bars.error = ConnectionError("Alpaca is down")
    rules.rebalance(session_id)

    automation = rules.client.get("/api/v1/dashboard/overview?range=1M").json()["automation"]

    [failing] = automation["failing_sessions"]
    assert failing["id"] == session_id
    assert failing["model"] is None
    assert failing["model_retired"] is False
    assert "Alpaca is down" in failing["error"]


def test_dashboard_gives_rules_portfolios_their_own_kind_and_no_ai_cost_row(
    rules: RulesPortfolios,  # noqa: F811
) -> None:
    session_id = rules.build()

    sessions = rules.client.get("/api/v1/dashboard/overview?range=1M").json()["sessions"]
    costs = rules.client.get("/api/v1/dashboard/ai-costs").json()

    assert [(row["id"], row["kind"]) for row in sessions] == [(session_id, "rules")]
    assert costs["portfolios"] == []


def test_holdings_overlap_covers_rules_portfolios(rules: RulesPortfolios) -> None:  # noqa: F811
    first = rules.build()
    second = rules.build(rule_version="without_indicators")
    rules.rebalance(first)
    rules.rebalance(second)

    overlap = rules.client.get("/api/v1/dashboard/holdings-overlap").json()

    assert overlap["invested_portfolio_count"] == 2
    assert {overlap["pairs"][0]["a_id"], overlap["pairs"][0]["b_id"]} == {first, second}
