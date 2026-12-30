"""Unit tests for the universe-evaluation agent's prompt and output wiring.

No network calls: these exercise the prompt builder and confirm the agent is
constructed with the Pydantic ``output_type`` and surfaces timeouts as the
domain error.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest
from tests.fakes import FakeClients

from cadence.agents import build_agent
from cadence.assets import universe_agent as agent_module
from cadence.assets.errors import AssetEvaluationUnavailableError
from cadence.assets.universe_agent import (
    OpenAIUniverseEvaluationAgent,
    RosterEntry,
    UniverseEvaluationOutput,
    UniverseSummary,
    build_universe_evaluation_prompt,
)
from cadence.credentials.context import run_keys


@pytest.fixture(autouse=True)
def _run_keys() -> Iterator[None]:
    """Agent runs need a key set (the owner's or the platform's); give them a fake one."""
    with run_keys(FakeClients().full_keys(None)):
        yield



def _summary() -> UniverseSummary:
    return UniverseSummary(
        name="S&P 500",
        index="S&P 500",
        total=5,
        eligible_count=4,
        ineligible_count=1,
        sector_counts={"technology": 3, "energy": 1, "none": 1},
        top_concentrations=[("technology", 3), ("energy", 1)],
        unpriceable_listings=["AIR.PA", "TTE.PA"],
        sector_roster=(
            (
                "technology",
                (
                    RosterEntry("AAPL", "Apple Inc.", True),
                    RosterEntry("MSFT", "Microsoft Corp.", True),
                    RosterEntry("NVDA", "NVIDIA Corp.", False),
                ),
            ),
            ("energy", (RosterEntry("XOM", "Exxon Mobil Corp.", True),)),
            ("Unsectored", (RosterEntry("NEW", "New Corp.", True),)),
        ),
    )


def test_prompt_includes_totals_composition_and_listings() -> None:
    prompt = build_universe_evaluation_prompt(_summary())

    assert "5 stocks" in prompt
    assert "4 eligible" in prompt
    assert "1 ineligible" in prompt
    # Sector composition rendered largest-first.
    assert "technology 3" in prompt
    assert "none 1" in prompt
    # Foreign/unpriceable listings surfaced by ticker.
    assert "AIR.PA" in prompt
    assert "TTE.PA" in prompt
    # No numeric scoring is requested.
    assert "numeric scores" in prompt


def test_prompt_states_cadence_trading_scope() -> None:
    prompt = build_universe_evaluation_prompt(_summary()).lower()

    # Scope: US-tradable individual stocks, long-only.
    assert "us-tradable individual stocks" in prompt
    assert "do not suggest crypto" in prompt
    assert "long-only" in prompt
    # Unsupported instrument classes are called out as out of scope.
    assert "etf" in prompt
    assert "fixed-income" in prompt
    # Suggestions must not recommend the unsupported classes.
    assert "do not recommend" in prompt


def test_prompt_handles_empty_listings() -> None:
    summary = UniverseSummary(
        name="S&P 500",
        index="S&P 500",
        total=2,
        eligible_count=2,
        ineligible_count=0,
        sector_counts={"technology": 2},
        top_concentrations=[("technology", 2)],
        unpriceable_listings=[],
        sector_roster=(
            (
                "technology",
                (
                    RosterEntry("AAPL", "Apple Inc.", True),
                    RosterEntry("MSFT", "Microsoft Corp.", True),
                ),
            ),
        ),
    )
    prompt = build_universe_evaluation_prompt(summary)

    assert "Foreign/unpriceable listings: none" in prompt


def test_prompt_lists_roster_and_forbids_duplicate_suggestions() -> None:
    prompt = build_universe_evaluation_prompt(_summary())

    # The roster block names each holding as "TICKER — Name" under its sector.
    assert "Stocks already in the universe (grouped by sector)" in prompt
    assert "technology (3):" in prompt
    assert "AAPL — Apple Inc." in prompt
    assert "XOM — Exxon Mobil Corp." in prompt
    # Stocks without a sector grouped under their own heading.
    assert "Unsectored (1):" in prompt
    assert "NEW — New Corp." in prompt
    # Ineligible holdings flagged inline.
    assert "NVDA — NVIDIA Corp. [INELIGIBLE]" in prompt
    # The agent is told to suggest only tickers that are not already present.
    lowered = prompt.lower()
    assert "not already in the roster" in lowered


def test_prompt_handles_empty_roster() -> None:
    summary = UniverseSummary(
        name="S&P 500",
        index="S&P 500",
        total=0,
        eligible_count=0,
        ineligible_count=0,
        sector_counts={},
        top_concentrations=[],
        unpriceable_listings=[],
        sector_roster=(),
    )
    prompt = build_universe_evaluation_prompt(summary)

    assert "Stocks already in the universe (grouped by sector):\nnone" in prompt


def test_prompt_is_deterministic_for_a_fixed_summary() -> None:
    summary = _summary()

    assert build_universe_evaluation_prompt(summary) == (
        build_universe_evaluation_prompt(summary)
    )


@pytest.mark.parametrize(
    "instructions", [agent_module._STOCK_INSTRUCTIONS, agent_module._CRYPTO_INSTRUCTIONS]
)
def test_agent_instructions_forbid_suggesting_existing_holdings(instructions: str) -> None:
    assert "already in that roster" in instructions.lower()
    assert "not already present" in instructions.lower()


def _crypto_summary() -> UniverseSummary:
    return UniverseSummary(
        name="Crypto",
        index=None,
        total=2,
        eligible_count=1,
        ineligible_count=1,
        sector_counts={"none": 2},
        top_concentrations=[],
        unpriceable_listings=[],
        sector_roster=(
            (
                "Unsectored",
                (
                    RosterEntry("BTC-USD", "Bitcoin", True),
                    RosterEntry("NEW-USD", "New Coin", False),
                ),
            ),
        ),
    )


def test_crypto_prompt_names_its_assets_but_no_index_or_sector() -> None:
    prompt = build_universe_evaluation_prompt(_crypto_summary())

    assert "2 crypto assets" in prompt
    assert "BTC-USD — Bitcoin" in prompt
    assert "NEW-USD — New Coin [INELIGIBLE]" in prompt
    assert "Suggest only crypto" in prompt
    for word in ("index", "sector", "country"):
        assert word not in prompt.lower()


@pytest.mark.parametrize(
    ("summary", "instructions"),
    [
        (_summary(), agent_module._STOCK_INSTRUCTIONS),
        (_crypto_summary(), agent_module._CRYPTO_INSTRUCTIONS),
    ],
    ids=["stocks", "crypto"],
)
def test_agent_gets_the_instructions_of_the_universe(
    monkeypatch: pytest.MonkeyPatch, summary: UniverseSummary, instructions: str
) -> None:
    used: list[object] = []

    class _Runner:
        @staticmethod
        async def run(agent: object, *args: object, **kwargs: object) -> object:
            used.append(agent.instructions)  # type: ignore[attr-defined]
            raise RuntimeError("stop here")

    monkeypatch.setattr(agent_module, "Runner", _Runner)

    with pytest.raises(AssetEvaluationUnavailableError):
        OpenAIUniverseEvaluationAgent().evaluate(summary)

    assert used == [instructions]


def test_evaluate_raises_domain_error_on_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _NeverFinishes:
        @staticmethod
        async def run(*args: object, **kwargs: object) -> object:
            await asyncio.sleep(1)
            raise AssertionError("should have timed out")  # pragma: no cover

    monkeypatch.setattr(agent_module, "Runner", _NeverFinishes)
    monkeypatch.setattr(
        agent_module.settings, "RECOMMENDER_AGENT_TIMEOUT_SECONDS", 0
    )

    with pytest.raises(AssetEvaluationUnavailableError) as excinfo:
        OpenAIUniverseEvaluationAgent().evaluate(_summary())

    assert "timed out" in str(excinfo.value)


def test_evaluation_agent_uses_pydantic_output_type() -> None:
    agent = build_agent(
        name="AssetUniverseEvaluationAgent",
        instructions="x",
        output_type=UniverseEvaluationOutput,
    )
    assert agent.output_type is UniverseEvaluationOutput
