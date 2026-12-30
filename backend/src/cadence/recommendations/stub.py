"""A deterministic, offline stand-in for the recommender agent.

Enabled only when ``RECOMMENDER_STUB`` is set. It makes no network calls and
proposes a canned pool of well-known, liquid large-cap tickers per requested
category. Every proposal still flows through the real server-side eligibility
re-validation (:func:`cadence.assets.service.add_asset`), so an end-to-end
smoke can exercise the full create -> validate -> add pipeline without an
OpenAI or SerpAPI key. Production behavior is unchanged: the default agent still
requires ``OPENAI_API_KEY`` and fails cleanly when it is missing.
"""

from __future__ import annotations

from cadence.assets.category import UniverseKey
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
    StockWithReason,
    WatchlistReview,
    WatchlistReviewRequest,
)

#: Canned, liquid large-cap tickers per category. Chosen to comfortably clear
#: the eligibility thresholds so the smoke actually adds assets.
_CANNED_TICKERS: dict[str, list[str]] = {
    "stock": ["NVDA", "GOOGL", "AMZN", "META", "JPM", "V", "JNJ", "WMT", "PG", "MA"],
    "etf": ["SPY", "QQQ", "VOO", "IVV", "VTI"],
    "crypto": ["BTC-USD", "ETH-USD"],
}

#: Categories without a dedicated pool fall back to the stock pool.
_FALLBACK_CATEGORY = "stock"


class StubRecommenderAgent:
    """Offline :class:`RecommenderAgent` returning canned candidates."""

    def build_prompt(
        self,
        categories: list[str],
        count: int,
        criteria: EligibilityCriteria,
        composition: UniverseComposition,
        exclude_tickers: list[str],
        target: RunTarget = RunTarget.UNIVERSE,
        universe: UniverseKey = UniverseKey.SP500,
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
        universe: UniverseKey = UniverseKey.SP500,
    ) -> RecommendationResult:
        # The offline stub makes no agent call and has one stock pool for every universe.
        _ = model, universe
        tickers = self._pool_for(categories, exclude_tickers)
        candidates = [
            RecommendationCandidate(
                ticker=ticker,
                rationale="Stub proposal: large-cap, liquid, long-listed.",
            )
            for ticker in tickers
        ]
        output = RecommendationOutput(candidates=candidates)
        # Simulate one web_search per candidate so the recorded tool-call count
        # on the run row is meaningful during the smoke.
        return RecommendationResult(output=output, tool_call_count=len(candidates))

    def review_watchlist(
        self, request: WatchlistReviewRequest, model: str | None = None
    ) -> WatchlistReview:
        """Rate the oldest stocks weakest and propose the canned stocks."""
        _ = model
        oldest_first = sorted(request.stocks, key=lambda stock: (stock.added_on, stock.ticker))
        candidates = (
            []
            if request.excess
            else self._pool_for([_FALLBACK_CATEGORY], list(request.excluded_tickers))
        )
        return WatchlistReview(
            removals=[
                StockWithReason(ticker=stock.ticker, reason="Stub: longest on the watchlist.")
                for stock in oldest_first[: request.excess or request.replacement_limit]
            ],
            candidates=[
                StockWithReason(ticker=ticker, reason="Stub: liquid and growing.")
                for ticker in candidates[: request.candidate_count]
            ],
        )

    def _pool_for(
        self, categories: list[str], exclude_tickers: list[str]
    ) -> list[str]:
        """Union the canned pools for the requested categories, order-preserving.

        Tickers already in the universe (``exclude_tickers``) are dropped so the
        stub mirrors the real agent's contract of never re-proposing existing
        assets.
        """
        requested = categories or [_FALLBACK_CATEGORY]
        excluded = {t.strip().upper() for t in exclude_tickers}
        seen: set[str] = set()
        pool: list[str] = []
        for category in requested:
            for ticker in _CANNED_TICKERS.get(category, _CANNED_TICKERS[_FALLBACK_CATEGORY]):
                if ticker in seen or ticker.upper() in excluded:
                    continue
                seen.add(ticker)
                pool.append(ticker)
        return pool
