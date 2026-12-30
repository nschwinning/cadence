"""Unit tests for the recommender agent's prompt and structured-output wiring.

No network calls: these exercise the prompt builder and confirm the agent is
constructed with the Pydantic ``output_type``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from tests.fakes import FakeClients

from cadence.agents import build_agent
from cadence.agents.tools import web_search
from cadence.assets.category import UniverseKey
from cadence.credentials.context import run_keys
from cadence.recommendations import agent as agent_module
from cadence.recommendations.agent import (
    EligibilityCriteria,
    OpenAIRecommenderAgent,
    RecommendationOutput,
    build_crypto_recommendation_prompt,
    build_recommendation_prompt,
    default_eligibility_criteria,
)
from cadence.recommendations.composition import (
    CompositionEntry,
    UniverseComposition,
)
from cadence.recommendations.errors import RecommendationAgentError


@pytest.fixture(autouse=True)
def _run_keys() -> Iterator[None]:
    """Agent runs need a key set (the owner's or the platform's); give them a fake one."""
    with run_keys(FakeClients().full_keys(None)):
        yield



def _criteria() -> EligibilityCriteria:
    return EligibilityCriteria(
        min_price_usd=5,
        min_avg_daily_turnover_usd=2_000_000,
        min_market_cap_usd=1_000_000_000,
        min_history_years=5,
    )


def _empty_composition() -> UniverseComposition:
    return UniverseComposition(total=0, sectors=(), countries=())


def _populated_composition() -> UniverseComposition:
    return UniverseComposition(
        total=12,
        sectors=(
            CompositionEntry(key="technology", count=8),
            CompositionEntry(key="financial-services", count=4),
            CompositionEntry(key="energy", count=0),
        ),
        countries=(
            CompositionEntry(key="United States", count=9),
            CompositionEntry(key="Germany", count=3),
        ),
    )


def test_prompt_asks_for_stocks_and_names_the_thresholds() -> None:
    prompt = build_recommendation_prompt(
        count=7,
        criteria=_criteria(),
        composition=_empty_composition(),
        exclude_tickers=[],
    )

    assert "Find up to 7 distinct stocks" in prompt
    assert "no crypto" in prompt
    # Thresholds appear (thousands-separated).
    assert "2,000,000" in prompt
    assert "1,000,000,000" in prompt
    assert "5 USD" in prompt
    assert "5 years" in prompt


def test_prompt_includes_composition_and_diversification_steer() -> None:
    prompt = build_recommendation_prompt(
        count=3,
        criteria=_criteria(),
        composition=_populated_composition(),
        exclude_tickers=[],
    )

    # The current composition is surfaced, including a zero-count (absent) sector.
    assert "12 assets" in prompt
    assert "technology 8" in prompt
    assert "financial-services 4" in prompt
    assert "energy 0" in prompt
    assert "United States 9" in prompt
    assert "Germany 3" in prompt
    assert "under-represented" in prompt
    assert "for the S&P 500 universe" in prompt
    assert "follows the S&P 500 index" in prompt


def test_prompt_names_the_universe_of_the_run() -> None:
    prompt = build_recommendation_prompt(
        count=3,
        criteria=_criteria(),
        composition=_populated_composition(),
        exclude_tickers=[],
        universe=UniverseKey.SP_MIDCAP_400,
    )

    assert "for the S&P MidCap 400 universe" in prompt
    assert "follows the S&P MidCap 400 index" in prompt
    assert "S&P 500" not in prompt


def test_prompt_handles_empty_universe() -> None:
    prompt = build_recommendation_prompt(
        count=3,
        criteria=_criteria(),
        composition=_empty_composition(),
        exclude_tickers=[],
    )

    assert "currently empty" in prompt
    # The index preference is still expressed for an empty universe.
    assert "S&P 500" in prompt


def test_prompt_lists_excluded_tickers() -> None:
    prompt = build_recommendation_prompt(
        count=3,
        criteria=_criteria(),
        composition=_populated_composition(),
        exclude_tickers=["AAPL", "MSFT", "SAP.DE"],
    )

    # Each existing ticker is surfaced as a do-not-propose exclusion.
    assert "AAPL" in prompt
    assert "MSFT" in prompt
    assert "SAP.DE" in prompt
    assert "already in the universe" in prompt
    assert "Do NOT propose" in prompt


def test_crypto_prompt_asks_only_for_crypto_and_names_no_index_or_sector() -> None:
    prompt = build_crypto_recommendation_prompt(4, _criteria(), ["BTC-USD"])

    assert "up to 4 distinct crypto assets for the Crypto universe" in prompt
    assert "Propose only crypto" in prompt
    assert "BTC-USD" in prompt
    assert "index" not in prompt
    assert "sector" not in prompt


def test_default_criteria_match_asset_constants() -> None:
    from cadence.assets import constants as c

    criteria = default_eligibility_criteria()
    assert criteria.min_price_usd == c.MIN_PRICE_USD
    assert criteria.min_avg_daily_turnover_usd == c.MIN_AVG_DAILY_TURNOVER_USD
    assert criteria.min_market_cap_usd == c.MIN_MARKET_CAP_USD
    assert criteria.min_history_years == c.MIN_HISTORY_YEARS


def test_recommend_raises_clear_error_on_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A run that exceeds the timeout surfaces an actionable error, not the bare
    empty-string ``TimeoutError`` that ``asyncio`` raises."""

    class _NeverFinishes:
        @staticmethod
        async def run(*args: object, **kwargs: object) -> object:
            await asyncio.sleep(1)
            raise AssertionError("should have timed out")  # pragma: no cover

    monkeypatch.setattr(agent_module, "Runner", _NeverFinishes)
    monkeypatch.setattr(
        agent_module.settings, "RECOMMENDER_AGENT_TIMEOUT_SECONDS", 0
    )

    with pytest.raises(RecommendationAgentError) as excinfo:
        OpenAIRecommenderAgent().recommend(
            categories=["stock"],
            count=3,
            criteria=_criteria(),
            composition=_empty_composition(),
            exclude_tickers=[],
        )

    message = str(excinfo.value)
    assert "timed out" in message
    assert "RECOMMENDER_AGENT_TIMEOUT_SECONDS" in message


def test_recommender_agent_uses_pydantic_output_type() -> None:
    agent = build_agent(
        name="AssetRecommenderAgent",
        instructions="x",
        output_type=RecommendationOutput,
        tools=[web_search],
    )
    assert agent.output_type is RecommendationOutput
