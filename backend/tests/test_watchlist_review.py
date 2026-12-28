"""What the AI is asked in the weekly review of the watchlist, and the stub's answer."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from tests.fakes import FakeClients

from cadence.credentials.context import run_keys
from cadence.recommendations import agent as agent_module
from cadence.recommendations.agent import OpenAIRecommenderAgent
from cadence.recommendations.errors import RecommendationAgentError
from cadence.recommendations.stub import StubRecommenderAgent
from cadence.recommendations.watchlist_review import (
    ReviewedStock,
    WatchlistReviewRequest,
    build_watchlist_review_prompt,
)

OLD = ReviewedStock("OLD", "Old Inc.", "technology", date(2026, 1, 5), 2.5e9)
YOUNG = ReviewedStock("YOUNG", None, None, date(2026, 6, 1), None)


def _request(**changes: Any) -> WatchlistReviewRequest:
    values: dict[str, Any] = {
        "stocks": [YOUNG, OLD],
        "excluded_tickers": ["AAPL", "NVDA", "OLD", "YOUNG"],
        "excess": 0,
        "missing": 2,
        "replacement_limit": 1,
        "candidate_count": 4,
        **changes,
    }
    return WatchlistReviewRequest(**values)


def test_prompt_describes_the_stocks_and_what_may_change() -> None:
    prompt = build_watchlist_review_prompt(_request())

    assert "- OLD: Old Inc., technology, market cap 2.5 bn USD" in prompt
    assert "on the watchlist since 2026-01-05" in prompt
    assert "- YOUNG: unknown name, unknown sector, unknown market cap" in prompt
    assert "at most 1." in prompt
    assert "up to 4 new emerging companies" in prompt
    assert "2 of them fill free places" in prompt
    assert "above\n5 USD" in prompt
    assert "2,000,000 USD" in prompt
    assert "AAPL, NVDA, OLD, YOUNG" in prompt


def test_prompt_for_a_list_that_is_too_long_asks_only_for_removals() -> None:
    prompt = build_watchlist_review_prompt(_request(excess=1, missing=0, replacement_limit=0))

    assert "Name exactly 1 of its stocks to remove" in prompt
    assert "Do not propose new stocks" in prompt
    assert "AAPL" not in prompt


def test_prompt_for_an_empty_watchlist() -> None:
    assert "The watchlist is empty." in build_watchlist_review_prompt(_request(stocks=[]))


def test_stub_replaces_the_oldest_and_proposes_no_excluded_stock() -> None:
    review = StubRecommenderAgent().review_watchlist(_request())

    assert [stock.ticker for stock in review.removals] == ["OLD"]
    assert [stock.ticker for stock in review.candidates] == ["GOOGL", "AMZN", "META", "JPM"]
    assert all(stock.reason for stock in [*review.removals, *review.candidates])


def test_stub_shortens_a_list_that_is_too_long_without_candidates() -> None:
    review = StubRecommenderAgent().review_watchlist(
        _request(excess=2, missing=0, replacement_limit=0)
    )

    assert [stock.ticker for stock in review.removals] == ["OLD", "YOUNG"]
    assert review.candidates == []


def test_review_that_takes_too_long_is_a_readable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    class Slow:
        @staticmethod
        async def run(*args: object, **kwargs: object) -> object:
            raise TimeoutError

    monkeypatch.setattr(agent_module, "Runner", Slow)

    with (
        run_keys(FakeClients().full_keys(None)),
        pytest.raises(RecommendationAgentError, match="timed out"),
    ):
        OpenAIRecommenderAgent().review_watchlist(_request(), "gpt-5.6-luna")
