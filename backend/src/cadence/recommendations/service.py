"""Recommender service: orchestration for a recommendation run.

A run is created in ``queued``, then executed: the agent proposes candidates,
Cadence re-validates each one server-side, and eligible new assets are added
(up to the requested count). Every phase transition and per-candidate outcome is
persisted so a poller can watch progress and inspect the result.

``add_asset`` from the assets domain commits internally, so an ineligible
candidate is removed with a follow-up delete rather than a savepoint rollback;
the observable result is identical — the ineligible asset is never persisted.
"""

from __future__ import annotations

import logging
from collections.abc import Collection

from sqlalchemy import select
from sqlalchemy.orm import Session

from cadence.agents import llm_trace
from cadence.assets.category import (
    SUPPORTED_CATEGORIES,
    AssetCategory,
    AssetList,
    AssetUniverse,
    UniverseKey,
)
from cadence.assets.errors import (
    DuplicateAssetError,
    MarketDataUnavailableError,
    UnknownTickerError,
    UnsupportedCategoryError,
    UntradeableTickerError,
)
from cadence.assets.fundamentals import FundamentalsProvider
from cadence.assets.market_data import MarketDataProvider
from cadence.assets.service import (
    add_asset,
    delete_asset,
    list_assets,
    lists_for,
    refresh_evaluation,
)
from cadence.broker.base import Broker
from cadence.credentials.context import run_keys
from cadence.credentials.service import PLATFORM, key_set
from cadence.dashboard.service import get_universe_composition
from cadence.platform_settings.service import (
    get_recommender_model,
    get_universe_target,
    get_watchlist_target,
)
from cadence.recommendations.agent import (
    RecommenderAgent,
    default_eligibility_criteria,
)
from cadence.recommendations.constants import (
    CANDIDATE_OVERFETCH_FACTOR,
    MIN_CANDIDATES_REQUESTED,
    CandidateOutcome,
    RunPhase,
    RunTarget,
)
from cadence.recommendations.errors import (
    RecommendationValidationError,
    RunBlockedError,
    RunNotFoundError,
)
from cadence.recommendations.models import RecommendationRun
from cadence.universe.constants import universe_name

logger = logging.getLogger(__name__)


def ensure_run_is_allowed(
    session: Session,
    target: RunTarget,
    categories: Collection[str],
    universe: AssetUniverse = AssetUniverse.SP500,
) -> None:
    """Raise :class:`RunBlockedError` if a scheduled update already fills the target."""
    if target == RunTarget.WATCHLIST and get_watchlist_target(session) is not None:
        raise RunBlockedError(
            "The weekly update fills the watchlist. Turn it off to discover companies yourself."
        )
    includes_stocks = not categories or AssetCategory.STOCK.value in categories
    if (
        target == RunTarget.UNIVERSE
        and universe is not AssetUniverse.CRYPTO
        and includes_stocks
        and get_universe_target(session, UniverseKey(universe.value)) is not None
    ):
        raise RunBlockedError(
            f"The monthly update chooses the stocks of the {universe_name(universe)} universe. "
            "Turn it off to get stocks recommended."
        )


def create_run(
    session: Session,
    count: int,
    categories: list[str],
    target: RunTarget = RunTarget.UNIVERSE,
    model: str | None = None,
    universe: AssetUniverse = AssetUniverse.SP500,
) -> int:
    """Validate the request and insert a queued run; return its id.

    ``categories`` may be empty: the target and the universe decide the category.

    ``model`` is the AI model the run will execute on; when ``None`` it resolves
    to the configured default recommender model. The resolved model is persisted
    on the run so every run records which model produced its candidates.

    Raises:
        RecommendationValidationError: if ``count`` is not positive, a category
            outside the supported set (stock, crypto) is requested, or a category
            that the target cannot take: a stock universe and the watchlist take only
            stocks, the Crypto universe only crypto.
    """
    if count <= 0:
        raise RecommendationValidationError("count must be greater than zero")
    supported = {c.value for c in SUPPORTED_CATEGORIES}
    unsupported = sorted(set(categories) - supported)
    if unsupported:
        raise RecommendationValidationError(
            f"unsupported categories {unsupported}; only "
            f"{sorted(supported)} are supported"
        )
    category = _category_of(target, universe).value
    if set(categories) - {category}:
        place = (
            "the watchlist"
            if target == RunTarget.WATCHLIST
            else f"the {universe_name(universe)} universe"
        )
        raise RecommendationValidationError(f"a run for {place} supports only {category}")

    run = RecommendationRun(
        status=RunPhase.QUEUED.value,
        target=target.value,
        universe=universe.value,
        model=model or get_recommender_model(session),
        requested_count=count,
        requested_categories=[category],
        tool_call_count=0,
        results=[],
    )
    session.add(run)
    session.commit()
    session.refresh(run)
    return run.id


def _category_of(target: RunTarget, universe: AssetUniverse) -> AssetCategory:
    """The only category a run for this target may add."""
    return AssetCategory.STOCK if target == RunTarget.WATCHLIST else universe.category


def get_run(session: Session, run_id: int) -> RecommendationRun:
    """Return a run by id or raise :class:`RunNotFoundError`."""
    run = session.get(RecommendationRun, run_id)
    if run is None:
        raise RunNotFoundError(f"Recommendation run {run_id} not found")
    return run


def list_runs(session: Session, limit: int = 20) -> list[RecommendationRun]:
    """Return recent runs, newest first."""
    return list(
        session.execute(
            select(RecommendationRun)
            .order_by(RecommendationRun.created_at.desc(), RecommendationRun.id.desc())
            .limit(limit)
        ).scalars()
    )


def _candidate_count(requested_count: int) -> int:
    """How many candidates to ask the agent for, given the requested count.

    Overfetch so dedup/eligibility filtering still has enough to reach the
    target; the requested count remains the hard cap on assets actually added.
    """
    return max(MIN_CANDIDATES_REQUESTED, requested_count * CANDIDATE_OVERFETCH_FACTOR)


def execute_run(
    session: Session,
    run_id: int,
    agent: RecommenderAgent,
    provider: MarketDataProvider,
    broker: Broker,
    fundamentals: FundamentalsProvider,
) -> None:
    """Drive a queued run to a terminal phase.

    Advances ``searching`` → ``validating`` → ``completed``. On any failure the
    run is marked ``failed`` with a readable reason; assets added before the
    failure are left intact and no partially-formed asset remains. A broker
    ``ConnectionError`` is systemic (Alpaca unconfigured/unreachable) and fails
    the whole run rather than being swallowed per-candidate.

    The run's ``target`` selects the prompt (universe vs emerging-companies
    watchlist) and the add path: a watchlist run adds candidates to the watchlist,
    does not reject them for maturity ineligibility, and fetches their
    SEC EDGAR fundamentals via ``fundamentals`` after adding.
    """
    run = get_run(session, run_id)
    try:
        target = RunTarget(run.target)
        universe = AssetUniverse(run.universe)
        criteria = default_eligibility_criteria()
        categories = [_category_of(target, universe).value]
        ask_for = _candidate_count(run.requested_count)
        # Snapshot the universe composition now so the agent is steered toward
        # under-represented sectors; the recorded prompt reflects it.
        composition = get_universe_composition(session, universe)
        # The tickers the target cannot take, passed to the agent as a hard exclusion
        # so it stops proposing them (server-side dedup remains as a safety net).
        exclude_tickers = [
            asset.ticker
            for asset in list_assets(session, lists=_excluded_lists(target, universe))
        ]

        # Phase: searching — record the exact prompt, then run the agent.
        run.prompt = agent.build_prompt(
            categories, ask_for, criteria, composition, exclude_tickers, target, universe
        )
        run.status = RunPhase.SEARCHING.value
        session.commit()

        # Recommendation runs are a shared job: they run on the platform key set.
        with run_keys(key_set(session, PLATFORM)), llm_trace(f"recommendation-run-{run.id}"):
            result = agent.recommend(
                categories,
                ask_for,
                criteria,
                composition,
                exclude_tickers,
                target,
                run.model,
                universe,
            )

        run.tool_call_count = result.tool_call_count
        run.status = RunPhase.VALIDATING.value
        session.commit()

        # Phase: validating — re-validate and add new assets (eligible only for a
        # universe run; emerging-but-ineligible allowed for a watchlist run).
        outcomes = _validate_and_add(
            session,
            provider,
            broker,
            fundamentals,
            candidates=[c.ticker for c in result.output.candidates],
            limit=run.requested_count,
            target=target,
            universe=universe,
        )
        run.results = outcomes
        run.status = RunPhase.COMPLETED.value
        session.commit()
    except Exception as exc:
        logger.exception("recommendation run %s failed", run_id)
        session.rollback()
        _mark_failed(session, run_id, str(exc) or exc.__class__.__name__)


def _excluded_lists(target: RunTarget, universe: AssetUniverse) -> tuple[AssetList, ...]:
    """Lists whose assets the target cannot take; the S&P 500 and the watchlist share none."""
    if target == RunTarget.WATCHLIST or universe is AssetUniverse.SP500:
        return (AssetList.SP500, AssetList.WATCHLIST)
    return (AssetList(universe.value),)


def _validate_and_add(
    session: Session,
    provider: MarketDataProvider,
    broker: Broker,
    fundamentals: FundamentalsProvider,
    candidates: list[str],
    limit: int,
    target: RunTarget = RunTarget.UNIVERSE,
    universe: AssetUniverse = AssetUniverse.SP500,
) -> list[dict[str, str | None]]:
    """Add new candidates up to ``limit``; return per-candidate outcomes.

    Reuses ``assets.service.add_asset`` (which enforces its own category and
    duplicate checks, and the brokerage tradability floor).

    For a **universe** run, an asset that comes back ineligible leaves the universe again
    so the hard eligibility filter holds; a stock of another list stays stored there. For a
    **watchlist** run, ineligible (emerging) names are kept — that is the point. An asset
    of a category that the target does not hold is recorded as an error and not stored.
    SEC EDGAR fundamentals are fetched on creation for every stock candidate
    (regardless of target) by ``add_asset`` itself, which is passed the provider.
    Adding stops once ``limit`` assets have been added.
    """
    is_watchlist = target == RunTarget.WATCHLIST
    lists = (
        {AssetCategory.STOCK: AssetList.WATCHLIST} if is_watchlist else lists_for(universe)
    )

    outcomes: list[dict[str, str | None]] = []
    added = 0

    for ticker in candidates:
        if added >= limit:
            break
        try:
            asset = add_asset(
                session,
                ticker,
                provider,
                broker,
                lists=lists,
                fundamentals=fundamentals,
            )
            if len(asset.lists) > 1:
                # Already stored for another list, so its evaluation can be old.
                refresh_evaluation(session, asset, provider, broker)
        except DuplicateAssetError:
            outcomes.append(_outcome(ticker, CandidateOutcome.SKIPPED_DUPLICATE))
            continue
        except (
            UnknownTickerError,
            MarketDataUnavailableError,
            UnsupportedCategoryError,
            UntradeableTickerError,
        ) as exc:
            # A single bad candidate (unknown, untradeable, or wrong category)
            # is recorded and skipped — it must not fail the whole run.
            outcomes.append(
                _outcome(ticker, CandidateOutcome.ERROR, str(exc) or type(exc).__name__)
            )
            continue

        if not is_watchlist and not asset.is_eligible:
            # Hard filter: never keep an ineligible asset in the universe.
            # Any fundamentals fetched during the add cascade-delete with it.
            delete_asset(session, asset.id, AssetList(universe.value))
            outcomes.append(_outcome(ticker, CandidateOutcome.SKIPPED_INELIGIBLE))
            continue

        added += 1
        outcomes.append(_outcome(ticker, CandidateOutcome.ADDED))

    return outcomes


def _outcome(
    ticker: str,
    outcome: CandidateOutcome,
    detail: str | None = None,
) -> dict[str, str | None]:
    return {"ticker": ticker, "outcome": outcome.value, "detail": detail}


def _mark_failed(session: Session, run_id: int, error: str) -> None:
    """Best-effort transition of a run to ``failed`` with a reason."""
    run = session.get(RecommendationRun, run_id)
    if run is None:
        return
    run.status = RunPhase.FAILED.value
    run.error = error
    session.commit()
