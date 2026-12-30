"""Test doubles for the market-data provider and recommender agent (no network)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import Future
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from cadence.agents.gateway import run_config_for_trace
from cadence.agents.tools import note_web_search
from cadence.ai_portfolio.agent import (
    AIPortfolioBuildResult,
    AIRebalanceResult,
    AITargetAllocation,
)
from cadence.assets.category import AssetUniverse
from cadence.assets.fundamentals import (
    SOURCE_SEC_EDGAR,
    Fundamentals,
    FundamentalsStatus,
)
from cadence.assets.market_data import AssetDetailData, AssetInfo, HistoryBar
from cadence.assets.universe_agent import (
    UniverseEvaluationOutput,
    UniverseSummary,
    build_universe_evaluation_prompt,
)
from cadence.bot_orchestrator.agent import (
    OrchestratorAgentResult,
    OrchestratorDecision,
    RunUsage,
)
from cadence.bot_orchestrator.errors import OrchestratorUnavailableError
from cadence.broker.models import AssetClass, BrokerAsset
from cadence.broker.stub import StubBroker
from cadence.news_sentiment.models import NewsItem, SentimentScore
from cadence.recommendations.agent import (
    EligibilityCriteria,
    RecommendationCandidate,
    RecommendationOutput,
    RecommendationResult,
    build_prompt_for_target,
)
from cadence.recommendations.composition import UniverseComposition
from cadence.recommendations.constants import RunTarget
from cadence.recommendations.watchlist_review import (
    WatchlistReview,
    WatchlistReviewRequest,
)
from cadence.strategy_bots.errors import BotSummaryUnavailableError
from cadence.strategy_bots.summary_agent import (
    BotSummaryOutput,
    build_bot_summary_prompt,
)

if TYPE_CHECKING:
    from cadence.strategy_bots.service import SessionSummaryStats


def _synthetic_series(
    ticker: str, start: date, end: date
) -> list[tuple[date, float]]:
    """Deterministic per-ticker daily close series over ``[start, end]``.

    Stable across calls (no randomness): the base level is derived from the
    ticker and each day drifts by a fixed small step, so offline/stub mode
    yields a reproducible series per ticker.
    """

    base = 50.0 + float(sum(ord(ch) for ch in ticker) % 50)
    out: list[tuple[date, float]] = []
    day = start
    step = 0
    while day <= end:
        out.append((day, round(base * (1.0 + 0.0005 * step), 4)))
        day += timedelta(days=1)
        step += 1
    return out


class FakeMarketDataProvider:
    """In-memory :class:`MarketDataProvider` for tests.

    Any of ``info_error``/``history_error``/``fx_error``/``detail_error`` can be
    set to an exception instance to simulate provider failures. ``detail_calls``
    counts the number of ``fetch_detail`` invocations so tests can assert the
    once-per-day cache avoids the provider.
    """

    def __init__(
        self,
        *,
        info: AssetInfo | None = None,
        history: list[HistoryBar] | None = None,
        fx_rates: dict[str, float] | None = None,
        detail: AssetDetailData | None = None,
        info_error: Exception | None = None,
        history_error: Exception | None = None,
        fx_error: Exception | None = None,
        detail_error: Exception | None = None,
        history_by_ticker: dict[str, list[HistoryBar]] | None = None,
        history_error_by_ticker: dict[str, Exception] | None = None,
        info_error_by_ticker: dict[str, Exception] | None = None,
        daily_closes_by_ticker: dict[str, list[tuple[date, float]]] | None = None,
        daily_closes_error: Exception | None = None,
        synthetic_closes: bool = False,
    ) -> None:
        self._info = info
        self._history = history or []
        self._fx_rates = fx_rates or {}
        self._detail = detail
        self._info_error = info_error
        self._history_error = history_error
        self._fx_error = fx_error
        self._detail_error = detail_error
        # Per-ticker overrides let a test vary history (or raise) by ticker.
        self._history_by_ticker = history_by_ticker or {}
        self._history_error_by_ticker = history_error_by_ticker or {}
        # Per-ticker info errors drive the dotted->dash class-share fallback:
        # raise for ``BRK.B`` but succeed for ``BRK-B``.
        self._info_error_by_ticker = info_error_by_ticker or {}
        # Price-history batch closes: explicit per-ticker series win; otherwise a
        # synthetic deterministic series (when enabled) or the closes derived
        # from configured history bars are returned, so backfill/ingestion paths
        # work offline. A ticker with no source is simply absent from the result.
        self._daily_closes_by_ticker = daily_closes_by_ticker or {}
        self._daily_closes_error = daily_closes_error
        self._synthetic_closes = synthetic_closes
        self.detail_calls = 0
        self.history_calls: list[str] = []
        self.daily_closes_calls: list[list[str]] = []

    def fetch_info(self, ticker: str) -> AssetInfo:
        if ticker in self._info_error_by_ticker:
            raise self._info_error_by_ticker[ticker]
        if self._info_error is not None:
            raise self._info_error
        assert self._info is not None, "FakeMarketDataProvider has no info configured"
        return self._info

    def fetch_history(self, ticker: str) -> list[HistoryBar]:
        self.history_calls.append(ticker)
        if ticker in self._history_error_by_ticker:
            raise self._history_error_by_ticker[ticker]
        if self._history_error is not None:
            raise self._history_error
        if ticker in self._history_by_ticker:
            return self._history_by_ticker[ticker]
        return self._history

    def fetch_fx_rate(self, currency: str) -> float:
        if self._fx_error is not None:
            raise self._fx_error
        if currency.upper() == "USD":
            return 1.0
        return self._fx_rates[currency.upper()]

    def fetch_daily_closes(
        self, tickers: list[str], start: date, end: date
    ) -> dict[str, list[tuple[date, float]]]:
        self.daily_closes_calls.append(list(tickers))
        if self._daily_closes_error is not None:
            raise self._daily_closes_error
        result: dict[str, list[tuple[date, float]]] = {}
        for ticker in tickers:
            series = self._daily_closes_for(ticker, start, end)
            if series:
                result[ticker] = sorted(series)
        return result

    def _daily_closes_for(
        self, ticker: str, start: date, end: date
    ) -> list[tuple[date, float]]:
        if ticker in self._daily_closes_by_ticker:
            return [
                (day, close)
                for day, close in self._daily_closes_by_ticker[ticker]
                if start <= day <= end
            ]
        if self._synthetic_closes:
            return _synthetic_series(ticker, start, end)
        bars = self._history_by_ticker.get(ticker, self._history)
        return [(bar.date, bar.close) for bar in bars if start <= bar.date <= end]

    def fetch_detail(self, ticker: str) -> AssetDetailData:
        self.detail_calls += 1
        if self._detail_error is not None:
            raise self._detail_error
        assert (
            self._detail is not None
        ), "FakeMarketDataProvider has no detail configured"
        return self._detail


class FakeRecommenderAgent:
    """In-memory :class:`RecommenderAgent` returning canned candidates.

    Set ``error`` to raise from :meth:`recommend` (to drive failure paths).
    ``recommend_calls`` records the ``(categories, count)`` of each call and
    ``exclude_calls`` records the exclusion list passed to each call. The prompt
    is built with the real builder so the recorded prompt is realistic.
    """

    def __init__(
        self,
        *,
        candidates: list[RecommendationCandidate] | None = None,
        tool_call_count: int = 0,
        error: Exception | None = None,
        review: WatchlistReview | None = None,
    ) -> None:
        self._candidates = candidates or []
        self._tool_call_count = tool_call_count
        self._error = error
        self.review = review or WatchlistReview()
        self.review_requests: list[WatchlistReviewRequest] = []
        self.recommend_calls: list[tuple[list[str], int]] = []
        self.exclude_calls: list[list[str]] = []
        self.target_calls: list[RunTarget] = []
        self.model_calls: list[str | None] = []

    def build_prompt(
        self,
        categories: list[str],
        count: int,
        criteria: EligibilityCriteria,
        composition: UniverseComposition,
        exclude_tickers: list[str],
        target: RunTarget = RunTarget.UNIVERSE,
        universe: AssetUniverse = AssetUniverse.SP500,
    ) -> str:
        return build_prompt_for_target(
            categories, count, criteria, composition, exclude_tickers, target, universe
        )

    def recommend(
        self,
        categories: list[str],
        count: int,
        criteria: EligibilityCriteria,
        composition: UniverseComposition,
        exclude_tickers: list[str],
        target: RunTarget = RunTarget.UNIVERSE,
        model: str | None = None,
        universe: AssetUniverse = AssetUniverse.SP500,
    ) -> RecommendationResult:
        self.recommend_calls.append((list(categories), count))
        self.exclude_calls.append(list(exclude_tickers))
        self.target_calls.append(target)
        self.model_calls.append(model)
        if self._error is not None:
            raise self._error
        return RecommendationResult(
            output=RecommendationOutput(candidates=list(self._candidates)),
            tool_call_count=self._tool_call_count,
        )

    def review_watchlist(
        self, request: WatchlistReviewRequest, model: str | None = None
    ) -> WatchlistReview:
        self.review_requests.append(request)
        if self._error is not None:
            raise self._error
        return self.review


class FakeFundamentalsProvider:
    """In-memory :class:`FundamentalsProvider` for tests (no network).

    ``by_ticker`` maps a ticker to the :class:`Fundamentals` to return; a ticker
    absent from the map yields an ``UNAVAILABLE`` result (the missing-CIK path).
    Set ``error`` to raise from :meth:`fetch_fundamentals` so the service's
    best-effort guard (which must still persist ``UNAVAILABLE`` and never fail the
    add) can be exercised. ``error_by_ticker`` raises only for specific tickers, so
    a batch-refresh test can drive one asset's failure while the rest succeed.
    ``fetch_calls`` records each ticker fetched.
    """

    def __init__(
        self,
        *,
        by_ticker: dict[str, Fundamentals] | None = None,
        error: Exception | None = None,
        error_by_ticker: dict[str, Exception] | None = None,
    ) -> None:
        self._by_ticker = {t.upper(): f for t, f in (by_ticker or {}).items()}
        self._error = error
        self._error_by_ticker = {
            t.upper(): e for t, e in (error_by_ticker or {}).items()
        }
        self.fetch_calls: list[str] = []

    def fetch_fundamentals(self, ticker: str) -> Fundamentals:
        self.fetch_calls.append(ticker)
        keyed = self._error_by_ticker.get(ticker.strip().upper())
        if keyed is not None:
            raise keyed
        if self._error is not None:
            raise self._error
        found = self._by_ticker.get(ticker.strip().upper())
        if found is not None:
            return found
        return Fundamentals(
            status=FundamentalsStatus.UNAVAILABLE, source=SOURCE_SEC_EDGAR
        )


class FakeSentimentScorer:
    """In-memory :class:`SentimentScorer` for tests (no network).

    ``by_text`` maps an exact scored text to the :class:`SentimentScore` to return;
    a text absent from the map falls back to ``default`` (a neutral score when not
    given). Set ``error`` to raise from :meth:`score` so the service's degradation
    guard (which must still yield "sentiment unavailable" and never fail a
    rebalance) can be exercised. Set ``empty=True`` to return ``[]`` regardless,
    simulating a scorer that could not score (e.g. an unreachable sidecar).
    ``score_calls`` records each batch of texts passed.
    """

    def __init__(
        self,
        *,
        by_text: dict[str, SentimentScore] | None = None,
        default: SentimentScore | None = None,
        error: Exception | None = None,
        empty: bool = False,
    ) -> None:
        self._by_text = by_text or {}
        self._default = default or SentimentScore(
            positive=0.34, neutral=0.33, negative=0.33
        )
        self._error = error
        self._empty = empty
        self.score_calls: list[list[str]] = []

    def score(self, texts: Sequence[str]) -> list[SentimentScore]:
        self.score_calls.append(list(texts))
        if self._error is not None:
            raise self._error
        if self._empty:
            return []
        return [self._by_text.get(text, self._default) for text in texts]


class FakeNewsSource:
    """In-memory :class:`NewsSource` for tests (no network).

    ``by_ticker`` maps a ticker to the :class:`NewsItem` list to return; a ticker
    absent from the map yields no items (the no-news degradation path). Set
    ``error`` to raise from :meth:`fetch_news` so the service's degradation guard
    can be exercised. ``fetch_calls`` records each ticker fetched.
    """

    def __init__(
        self,
        *,
        by_ticker: dict[str, list[NewsItem]] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._by_ticker = {t.upper(): items for t, items in (by_ticker or {}).items()}
        self._error = error
        self.fetch_calls: list[str] = []

    def fetch_news(
        self, ticker: str, *, start: datetime, limit: int
    ) -> list[NewsItem]:
        self.fetch_calls.append(ticker)
        if self._error is not None:
            raise self._error
        items = [
            item
            for item in self._by_ticker.get(ticker.strip().upper(), [])
            if item.published_at >= start
        ]
        items.sort(key=lambda item: item.published_at, reverse=True)
        return items[:limit]


class FakeUniverseEvaluationAgent:
    """In-memory :class:`UniverseEvaluationAgent` returning a canned evaluation.

    Set ``error`` to raise from :meth:`evaluate` (to drive the failure path that
    surfaces as HTTP 502 and leaves any existing evaluation intact).
    ``evaluate_calls`` records each :class:`UniverseSummary` passed so tests can
    assert the summary the service built. The prompt is built with the real
    builder so the recorded prompt is realistic.
    """

    def __init__(
        self,
        *,
        output: UniverseEvaluationOutput | None = None,
        error: Exception | None = None,
    ) -> None:
        self._output = output or UniverseEvaluationOutput(
            narrative="A reasonably diversified universe.",
            strengths=["Broad sector coverage"],
            concerns=["Some concentration in technology"],
            suggestions=["Add exposure to utilities"],
        )
        self._error = error
        self.evaluate_calls: list[UniverseSummary] = []

    def build_prompt(self, summary: UniverseSummary) -> str:
        return build_universe_evaluation_prompt(summary)

    def evaluate(self, summary: UniverseSummary) -> UniverseEvaluationOutput:
        self.evaluate_calls.append(summary)
        if self._error is not None:
            raise self._error
        return self._output


class FakeBotSummaryAgent:
    """In-memory :class:`BotSessionSummaryAgent` returning a canned recap.

    ``calls`` counts :meth:`summarize` invocations so tests can assert the cache
    hit skips the agent and a fingerprint change regenerates. Set ``fail=True`` to
    raise :class:`BotSummaryUnavailableError` (the graceful-degradation path that
    leaves the narrative absent). The prompt is built with the real builder.
    """

    def __init__(
        self,
        *,
        output: BotSummaryOutput | None = None,
        fail: bool = False,
    ) -> None:
        self._output = output or BotSummaryOutput(
            headline="The session closed in the green.",
            narrative="It ran steadily and finished ahead of its benchmark.",
        )
        self._fail = fail
        self.calls = 0

    def build_prompt(self, stats: SessionSummaryStats) -> str:
        return build_bot_summary_prompt(stats)

    def summarize(self, stats: SessionSummaryStats) -> BotSummaryOutput:
        self.calls += 1
        if self._fail:
            raise BotSummaryUnavailableError("the summary could not be generated")
        return self._output


class FakeAIPortfolioAgent:
    """In-memory :class:`AIPortfolioAgent` returning canned structured output.

    Set ``rebalance_error`` to drive the failure path. ``rebalance_calls`` records
    the keyword arguments of each call so tests can assert the service passed flags
    (risk profile, model, ...) through.

    A ``build_result`` seeds a session's OPENING ALLOCATION: the opening allocation
    now runs as the session's first rebalance (see ``flows/build.py``), so the first
    ``rebalance`` call derives its targets from the build picks (see
    :meth:`_opening_allocation_from_build`).

    ``research_queries`` simulates the agent doing web searches: each entry is
    emitted via :func:`note_web_search` when ``rebalance`` runs, so — since the
    service wraps the agent call in ``record_web_searches()`` — the run's research
    transcript is captured exactly as it would be with the real agent. The emission
    happens BEFORE any configured error is raised, mirroring how research performed
    mid-run survives a later failure.
    """

    def __init__(
        self,
        *,
        build_result: AIPortfolioBuildResult | None = None,
        rebalance_result: AIRebalanceResult | None = None,
        rebalance_error: Exception | None = None,
        research_queries: list[str] | None = None,
    ) -> None:
        self._build_result = build_result
        self._rebalance_result = rebalance_result
        self._rebalance_error = rebalance_error
        self._research_queries = research_queries or []
        self.rebalance_calls: list[dict[str, Any]] = []

    def _emit_research(self) -> None:
        """Record each configured query as a web search on the active recorder."""
        for query in self._research_queries:
            note_web_search(
                query, {"organic_results": [{"title": f"result for {query}"}]}
            )

    def rebalance(
        self,
        holdings: list[dict[str, Any]],
        account_summary: dict[str, Any],
        candidates: list[dict[str, Any]],
        risk_profile: str = "balanced",
        instructions: str = "",
        input_template: str = "",
        guardrails: Any = None,
        recent_outcomes: Any = None,
        model: str | None = None,
        run_date: Any = None,
        universe: Any = None,
    ) -> AIRebalanceResult:
        self.rebalance_calls.append(
            {
                "holdings": holdings,
                "account_summary": account_summary,
                "candidates": candidates,
                "risk_profile": risk_profile,
                "instructions": instructions,
                "input_template": input_template,
                "guardrails": guardrails,
                "recent_outcomes": recent_outcomes,
                "model": model,
                "run_date": run_date,
                "universe": universe,
                # The spend-log run config active during this call, so tests can
                # assert the flow threaded the trace/session/portfolio metadata.
                "trace_run_config": run_config_for_trace(),
            }
        )
        self._emit_research()
        if self._rebalance_error is not None:
            raise self._rebalance_error
        # The opening allocation now runs as the FIRST explicit rebalance after a
        # build — the session's first scheduled daily rebalance in production, or the
        # seeding rebalance that ``_seed_session`` runs in tests — not inside the
        # build flow. So the FIRST rebalance call represents that opening allocation:
        # when a ``build_result`` is configured, derive the opening targets from the
        # build picks so a build-then-rebalance test seeds the build's holdings on the
        # opening allocation and applies the explicit ``rebalance_result`` on the next
        # call — mirroring the "allocate from the build picks, then re-target" flow.
        is_opening_allocation = len(self.rebalance_calls) == 1
        if is_opening_allocation and self._build_result is not None:
            return self._opening_allocation_from_build(self._build_result)
        assert (
            self._rebalance_result is not None
        ), "FakeAIPortfolioAgent has no rebalance_result"
        return self._rebalance_result

    @staticmethod
    def _opening_allocation_from_build(
        build: AIPortfolioBuildResult,
    ) -> AIRebalanceResult:
        """Convert a build result's picks into the opening-allocation targets."""
        return AIRebalanceResult(
            evaluation_summary=build.overall_thesis,
            target_allocations=[
                AITargetAllocation(
                    ticker=stock.ticker,
                    company_name=stock.company_name,
                    allocation_pct=stock.allocation_pct,
                    investment_thesis=stock.investment_thesis,
                    confidence=stock.confidence,
                )
                for stock in build.stocks
            ],
            portfolio_health="healthy",
        )


class FakeBroker(StubBroker):
    """A :class:`StubBroker` with tunable asset-lookup behavior for add-time tests.

    Inherits the stub's full trading behavior and overrides only ``get_asset`` so
    tests can drive the authoritative tradability check:

    - ``not_tradable``: symbols returned as listed but *not* tradable.
    - ``not_found``: symbols the broker does not list at all (→ ``None``).
    - ``connection_error``: when set, every ``get_asset`` raises it, simulating an
      unconfigured/unreachable Alpaca (the hard-require 503 path).
    - ``fractionable``: symbols the broker reports as fractionable (overriding the
      stub default, which marks only crypto fractionable).
    - ``raise_for``: symbols whose individual ``get_asset`` raises, simulating a
      transient per-asset error (used by the fractionability backfill fail-open test).

    ``get_asset_calls`` records each ``(symbol, asset_class)`` for assertions.
    Symbols are compared case-insensitively. Without any knob set, behavior matches
    :class:`StubBroker` (tradable, dotted equities rejected).
    """

    def __init__(
        self,
        *,
        not_tradable: set[str] | None = None,
        not_found: set[str] | None = None,
        connection_error: ConnectionError | None = None,
        fractionable: set[str] | None = None,
        raise_for: set[str] | None = None,
        initial_cash: float = 100_000.0,
    ) -> None:
        super().__init__(initial_cash=initial_cash)
        self._not_tradable = {s.upper() for s in (not_tradable or set())}
        self._not_found = {s.upper() for s in (not_found or set())}
        self._connection_error = connection_error
        self._fractionable = {s.upper() for s in (fractionable or set())}
        self._raise_for = {s.upper() for s in (raise_for or set())}
        self.get_asset_calls: list[tuple[str, AssetClass]] = []

    def get_asset(
        self, symbol: str, asset_class: AssetClass = AssetClass.EQUITY
    ) -> BrokerAsset | None:
        self.get_asset_calls.append((symbol, asset_class))
        if self._connection_error is not None:
            raise self._connection_error
        key = symbol.upper()
        if key in self._raise_for:
            raise ConnectionError(f"transient lookup failure for {symbol}")
        if key in self._not_found:
            return None
        base = super().get_asset(symbol, asset_class)
        if base is None:
            return None
        fractionable = True if key in self._fractionable else base.fractionable
        tradable = key not in self._not_tradable
        if tradable == base.tradable and fractionable == base.fractionable:
            return base
        return BrokerAsset(
            symbol=base.symbol,
            asset_class=base.asset_class,
            tradable=tradable,
            fractionable=fractionable,
        )


class RecordingNotifier:
    """A :class:`~cadence.notify.base.Notifier` that records every send.

    Each call appends ``(message, title)`` to :attr:`sent` so tests can assert
    what a rebalance pushed. ``raises=True`` makes :meth:`send` raise, exercising
    the service's best-effort guard (a broken notifier must not fail a rebalance).
    ``result`` is the value returned on a normal (non-raising) send.
    """

    def __init__(self, *, raises: bool = False, result: bool = True) -> None:
        self._raises = raises
        self._result = result
        self.sent: list[tuple[str, str | None]] = []

    def send(self, message: str, *, title: str | None = None) -> bool:
        self.sent.append((message, title))
        if self._raises:
            raise RuntimeError("notifier boom")
        return self._result


class ManualExecutor:
    """An executor that captures submitted jobs and runs them on demand.

    Satisfies the job runner's executor seam. Jobs are NOT run on ``submit`` (so
    tests can assert the caller returns before completion); call
    :meth:`run_pending` to execute them synchronously in the calling thread.
    ``fail_workers=True`` makes :meth:`run_pending` swallow job exceptions and
    complete the future with them, simulating a dead worker.
    """

    def __init__(self, *, run_immediately: bool = False) -> None:
        self._run_immediately = run_immediately
        self._pending: list[tuple[Future, Callable[..., object], tuple[object, ...]]] = []

    def submit(self, fn: Callable[..., object], /, *args: object) -> Future:
        future: Future = Future()
        if self._run_immediately:
            self._execute(future, fn, args)
        else:
            self._pending.append((future, fn, args))
        return future

    def run_pending(self) -> None:
        pending, self._pending = self._pending, []
        for future, fn, args in pending:
            self._execute(future, fn, args)

    @staticmethod
    def _execute(
        future: Future,
        fn: Callable[..., object],
        args: tuple[object, ...],
    ) -> None:
        try:
            future.set_result(fn(*args))
        except Exception as exc:  # noqa: BLE001 - surfaced via the future
            future.set_exception(exc)


class FakeOrchestratorAgent:
    """In-memory :class:`OrchestratorAgent`: returns a canned decision (or fails).

    Records each briefing and model it was asked to decide on.
    """

    def __init__(
        self,
        *,
        decision: OrchestratorDecision | None = None,
        fail: bool = False,
    ) -> None:
        self._decision = decision or OrchestratorDecision(
            market_summary="Calm tape; nothing to change."
        )
        self._fail = fail
        self.calls: list[tuple[dict[str, Any], str]] = []

    #: The canned usage every successful decision reports.
    USAGE = RunUsage(
        requests=2, input_tokens=1_000, output_tokens=234, total_tokens=1_234
    )

    def decide(
        self, briefing: dict[str, Any], *, model: str
    ) -> OrchestratorAgentResult:
        self.calls.append((briefing, model))
        if self._fail:
            raise OrchestratorUnavailableError(
                "The orchestrator decision timed out after 300s."
            )
        return OrchestratorAgentResult(decision=self._decision, usage=self.USAGE)


# Per-owner provider clients -----------------------------------------------------------
class FakeClients:
    """Per-owner fakes behind the key resolver (see the ``fake_clients`` fixture).

    Every owner has a full key set unless ``keys`` says otherwise; brokers come from
    ``brokers`` (per owner) or ``default_broker``. ``broker_calls`` records which owner
    each broker was built for, so tests can prove owners never share a broker.
    """

    def __init__(self) -> None:
        from cadence.broker.stub import StubBroker
        from cadence.notify.null import NullNotifier
        from cadence.strategy_bots.market_data import StubMarketData

        self.brokers: dict[Any, Any] = {}
        self.market_data: dict[Any, Any] = {}
        self.notifiers: dict[Any, Any] = {}
        self.keys: dict[Any, Any] = {}
        self.default_broker: Callable[[], Any] = StubBroker
        self.default_market_data: Callable[[], Any] = StubMarketData
        self.default_notifier: Callable[[], Any] = NullNotifier
        self.broker_calls: list[Any] = []

    def full_keys(self, owner: Any) -> Any:
        from cadence.credentials.constants import SearchProvider
        from cadence.credentials.service import (
            AlpacaKeys,
            ApiKey,
            KeySet,
            WebSearchKey,
        )

        tag = "platform" if owner is None else str(owner)[:8]
        return KeySet(
            owner=owner,
            alpaca=AlpacaKeys(key_id=f"PK-{tag}", secret=f"secret-{tag}"),
            openai=ApiKey(api_key=f"sk-openai-{tag}"),
            anthropic=ApiKey(api_key=f"sk-ant-{tag}"),
            web_search=WebSearchKey(provider=SearchProvider.SERPER, api_key=f"serper-{tag}"),
        )

    def resolver(self, db: Any) -> Any:
        from cadence.credentials.resolver import KeyResolver

        clients = self

        class _Resolver(KeyResolver):
            def keys(self, owner: Any) -> Any:
                return clients.keys.get(owner) or clients.full_keys(owner)

        def broker(keys: Any) -> Any:
            from cadence.credentials.constants import Provider

            keys.require(Provider.ALPACA)
            clients.broker_calls.append(keys.owner)
            return clients.brokers.get(keys.owner) or clients.default_broker()

        def market_data(keys: Any) -> Any:
            from cadence.credentials.constants import Provider

            keys.require(Provider.ALPACA)
            return clients.market_data.get(keys.owner) or clients.default_market_data()

        def notifier(keys: Any) -> Any:
            return clients.notifiers.get(keys.owner) or clients.default_notifier()

        return _Resolver(
            db,
            broker_factory=broker,
            market_data_factory=market_data,
            notifier_factory=notifier,
        )
