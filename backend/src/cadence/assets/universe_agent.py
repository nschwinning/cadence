"""The asset-universe evaluation agent and its structured contract.

The agent is asked to assess the whole asset universe — diversification,
sector/category concentration, quality, notable gaps, and foreign/unpriceable
listings — from a compact summary (not the raw rows), returning a Pydantic
:class:`UniverseEvaluationOutput`. :class:`UniverseEvaluationAgent` is the seam
service code depends on so tests can swap in a fake with no network. Unlike the
recommender, this agent uses no tools: it judges the supplied summary only.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import NamedTuple, Protocol, runtime_checkable

from agents.run import Runner
from pydantic import BaseModel, Field

from cadence.agents import build_agent, log_agent_run, run_config_for
from cadence.assets.errors import AssetEvaluationUnavailableError
from cadence.config import settings
from cadence.platform_settings.service import get_recommender_model

_AGENT_NAME = "AssetUniverseEvaluationAgent"

_AGENT_INSTRUCTIONS = """
You are a portfolio construction analyst reviewing a curated universe of
tradable assets. Assess the universe as a whole — its diversification,
sector/category concentration, overall quality, notable gaps, and any foreign or
unpriceable listings that cannot be traded. Judge only the summary you are given;
do not invent assets or facts not present in it. Write a concise markdown
narrative plus short bulleted findings. Do not assign numeric scores or ratings.
Keep each bullet to a single, specific sentence.

Scope — the portfolio this universe feeds can ONLY hold US-exchange-tradable
individual equities (common stocks) and crypto, and is managed long-only with
full-universe weight allocation (no shorting, leverage, options, or other
derivatives). It CANNOT hold ETFs, mutual funds, index funds, bond or
money-market funds, fixed-income instruments, cash-equivalents, or foreign
(non-US-listed) securities. Keep every suggestion within this scope — for
example adding specific individual US stocks or crypto to improve
diversification or sector balance, reducing concentration, addressing quality
gaps, or resolving a foreign/unpriceable listing by replacing it with its US
listing or ADR. NEVER recommend ETFs, funds, fixed income, bonds,
cash-equivalents, options, or any instrument class outside this scope.

The prompt lists the assets already in the universe, grouped by sector. NEVER
suggest adding a ticker that is already in that roster — every suggested addition
must name a ticker that is not already present.
""".strip()


class RosterEntry(NamedTuple):
    """One holding in the sector-grouped roster shown to the agent."""

    ticker: str
    name: str
    is_eligible: bool


@dataclass(frozen=True)
class UniverseSummary:
    """A compact, prompt-ready summary of the asset universe.

    Built by the service from the stored assets so the agent reasons about
    structure, not per-row data. ``category_counts`` and ``sector_counts`` map a
    label (a sector slug, or ``"none"`` for assets with no sector) to its count;
    ``top_concentrations`` lists the largest sector groups (label, count) for the
    concentration read; ``unpriceable_listings`` are tickers with no brokerage
    symbol (foreign/unpriceable listings). ``sector_roster`` lists the actual
    holdings grouped by sector (crypto under its own ``"Crypto"`` heading,
    no-sector equities under ``"Unsectored"``) so the agent knows exactly which
    assets are already present and does not suggest adding them. ``name`` and
    ``index`` say which universe this is and which index its stocks come from.
    """

    name: str
    index: str
    total: int
    eligible_count: int
    ineligible_count: int
    category_counts: dict[str, int]
    sector_counts: dict[str, int]
    top_concentrations: list[tuple[str, int]]
    unpriceable_listings: list[str]
    sector_roster: tuple[tuple[str, tuple[RosterEntry, ...]], ...]


class UniverseEvaluationOutput(BaseModel):
    """The agent's structured evaluation of the universe."""

    narrative: str = Field(
        description="Markdown prose assessing the universe as a whole"
    )
    strengths: list[str] = Field(
        default_factory=list,
        description="Bulleted strengths of the current universe",
    )
    concerns: list[str] = Field(
        default_factory=list,
        description="Bulleted concerns or risks in the current universe",
    )
    suggestions: list[str] = Field(
        default_factory=list,
        description="Bulleted suggestions to improve the universe",
    )


@runtime_checkable
class UniverseEvaluationAgent(Protocol):
    """Seam for producing an AI evaluation of the asset universe.

    Implemented by :class:`OpenAIUniverseEvaluationAgent` in production and by a
    fake in tests. ``evaluate`` is synchronous so the service stays fully sync;
    the real implementation drives the async SDK internally.
    """

    def evaluate(self, summary: UniverseSummary) -> UniverseEvaluationOutput:
        """Return a structured evaluation of the given universe summary."""
        ...

    def build_prompt(self, summary: UniverseSummary) -> str:
        """Return the exact prompt text that would be sent for this summary."""
        ...


def _render_counts(counts: dict[str, int]) -> str:
    """Render a label→count map as ``label n, label n`` (largest first)."""
    if not counts:
        return "none"
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return ", ".join(f"{label} {count}" for label, count in ordered)


def _render_roster(
    sector_roster: tuple[tuple[str, tuple[RosterEntry, ...]], ...],
) -> str:
    """Render the sector-grouped roster of holdings as a prompt block.

    Each sector is a ``Sector (count):`` heading followed by indented
    ``TICKER — Name`` lines, with ineligible holdings flagged inline. Returns
    ``"none"`` for an empty universe.
    """
    if not sector_roster:
        return "none"
    lines: list[str] = []
    for label, entries in sector_roster:
        lines.append(f"{label} ({len(entries)}):")
        for entry in entries:
            flag = " [INELIGIBLE]" if not entry.is_eligible else ""
            lines.append(f"  {entry.ticker} — {entry.name}{flag}")
    return "\n".join(lines)


def build_universe_evaluation_prompt(summary: UniverseSummary) -> str:
    """Compose the agent input from a universe summary.

    States the totals, eligibility split, category/sector composition, the
    largest concentrations, and any foreign/unpriceable listings, then asks for a
    narrative plus bulleted strengths/concerns/suggestions. Pure and
    deterministic for a given summary so it is unit-testable.
    """
    if summary.top_concentrations:
        concentration_line = ", ".join(
            f"{label} {count}" for label, count in summary.top_concentrations
        )
    else:
        concentration_line = "none"
    if summary.unpriceable_listings:
        unpriceable_line = (
            f"{len(summary.unpriceable_listings)} listing(s) with no tradable "
            f"brokerage symbol: {', '.join(summary.unpriceable_listings)}"
        )
    else:
        unpriceable_line = "none"
    return f"""
Assess the "{summary.name}" asset universe as a whole. It follows the
{summary.index} index.

Totals: {summary.total} assets ({summary.eligible_count} eligible,
{summary.ineligible_count} ineligible).

By category: {_render_counts(summary.category_counts)}
By sector: {_render_counts(summary.sector_counts)}
Largest concentrations (sector): {concentration_line}
Foreign/unpriceable listings: {unpriceable_line}

Assets already in the universe (grouped by sector):
{_render_roster(summary.sector_roster)}

Scope: this universe can only hold US-tradable individual stocks and crypto,
managed long-only. It cannot hold ETFs, mutual or index funds, bond or
money-market funds, fixed-income, cash-equivalents, or foreign (non-US-listed)
securities.

Evaluate diversification, sector and category concentration, overall quality,
notable gaps, and the risk from any foreign or unpriceable listings. Respond with
a markdown narrative plus bulleted strengths, concerns, and suggestions. Keep
every suggestion in scope — e.g. add specific individual stocks or crypto, reduce
concentration, address quality gaps, or resolve a foreign/unpriceable listing to
its US listing or ADR — and do not recommend ETFs, funds, fixed income, bonds,
cash-equivalents, options, or any out-of-scope instrument class. Only suggest
adding tickers that are NOT already in the roster above; never recommend adding an
asset that is already in the universe. Do not use numeric scores.
""".strip()


class OpenAIUniverseEvaluationAgent:
    """Production :class:`UniverseEvaluationAgent` backed by ``openai-agents``.

    Builds a tool-less structured-output agent and runs it once under a timeout.
    Runs on the effective recommender model (see ``platform_settings``). A
    timeout or SDK failure is surfaced as :class:`AssetEvaluationUnavailableError`
    so the caller leaves any existing evaluation intact.
    """

    def build_prompt(self, summary: UniverseSummary) -> str:
        return build_universe_evaluation_prompt(summary)

    def evaluate(self, summary: UniverseSummary) -> UniverseEvaluationOutput:
        prompt = self.build_prompt(summary)
        return asyncio.run(self._run(prompt))

    async def _run(self, prompt: str) -> UniverseEvaluationOutput:
        agent = build_agent(
            name=_AGENT_NAME,
            instructions=_AGENT_INSTRUCTIONS,
            output_type=UniverseEvaluationOutput,
        )
        timeout = settings.RECOMMENDER_AGENT_TIMEOUT_SECONDS
        try:
            with log_agent_run(_AGENT_NAME, str(agent.model)):
                result = await asyncio.wait_for(
                    Runner.run(
                        agent, prompt, max_turns=1, run_config=run_config_for(str(agent.model))
                    ),
                    timeout=timeout,
                )
        except TimeoutError as exc:
            raise AssetEvaluationUnavailableError(
                f"The universe evaluation timed out after {timeout}s."
            ) from exc
        except Exception as exc:
            raise AssetEvaluationUnavailableError(
                f"The universe evaluation could not be generated: {exc}"
            ) from exc
        output: UniverseEvaluationOutput = result.final_output
        return output


def get_universe_evaluation_model() -> str | None:
    """Return the model id used for evaluations (for persisting on the row)."""
    return get_recommender_model()
