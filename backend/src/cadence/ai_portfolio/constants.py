"""Enums and constants for the AI-managed portfolio capability.

An ``ai_portfolio_events`` row is the audit trail for one build or rebalance job.
``EventType``/``EventStatus`` values are stored as their string values (non-native
enums, like the rest of the codebase). The strategy key marks a paper-trading
session as AI-managed so the rebalance flows can find and validate it.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from cadence.portfolio_rules.rules import RuleVariant


class EventType(StrEnum):
    """Which AI job an :class:`~cadence.ai_portfolio.models.AIPortfolioEvent` records."""

    BUILD = "build"
    REBALANCE = "rebalance"
    CLOSE = "close"


class PromptKind(StrEnum):
    """Which rebalance-prompt family a :class:`RebalancePrompt` row belongs to.

    Versions are monotonic **per kind** and the active prompt is the highest
    version within a kind, so the weekday full-portfolio prompt (``REBALANCE``)
    and the weekend crypto-only prompt (``CRYPTO_REBALANCE``) evolve
    independently without one shadowing the other.
    """

    REBALANCE = "rebalance"
    CRYPTO_REBALANCE = "crypto_rebalance"


class EventStatus(StrEnum):
    """Lifecycle status of an AI portfolio event.

    ``QUEUED`` → ``RUNNING`` → a terminal status. ``PARTIAL`` means the job ran but
    some per-ticker orders failed; ``SKIPPED`` means a rebalance was a no-op because
    the market was closed (no orders were placed).
    """

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"


#: Statuses from which no further progress is made.
TERMINAL_STATUSES = frozenset(
    {
        EventStatus.SUCCEEDED,
        EventStatus.PARTIAL,
        EventStatus.FAILED,
        EventStatus.SKIPPED,
    }
)

#: Strategy key identifying an AI-managed buy-and-hold paper-trading session.
AI_STRATEGY_KEY = "ai_buy_hold"


class RuleVersion(StrEnum):
    """Which fixed rules a user chooses for a rules-based portfolio."""

    WITH_INDICATORS = "with_indicators"
    WITHOUT_INDICATORS = "without_indicators"


#: Strategy key a rules-based session gets for each rule version.
RULE_STRATEGY_KEYS: Mapping[RuleVersion, str] = {
    RuleVersion.WITH_INDICATORS: "technical_rules",
    RuleVersion.WITHOUT_INDICATORS: "ranking_rules",
}

#: Strategy keys of portfolios managed by the fixed rules, with their rule variant.
RULE_VARIANTS: Mapping[str, RuleVariant] = {
    RULE_STRATEGY_KEYS[RuleVersion.WITH_INDICATORS]: RuleVariant.MAIN,
    RULE_STRATEGY_KEYS[RuleVersion.WITHOUT_INDICATORS]: RuleVariant.WITHOUT_INDICATORS,
}

#: Portfolios that Cadence values, protects, rebalances and closes, whoever decides.
MANAGED_STRATEGY_KEYS = frozenset({AI_STRATEGY_KEY, *RULE_VARIANTS})

#: First rebalance-prompt version that drives the technical-indicator trend
#: strategy (seeded by the v3 migration). A session whose frozen prompt version is
#: at least this applies the deterministic uptrend gate and records per-run
#: trend-decision context; sessions frozen to an earlier (pre-trend) version keep
#: their original ungated behaviour and record no trend context.
TREND_PROMPT_VERSION = 3

#: First rebalance-prompt version that drives the company-fundamentals strategy
#: (seeded by the v4 migration). A session whose frozen prompt version is at least
#: this AND that opted into fundamentals attaches a per-ticker company-fundamentals
#: block to the agent's candidates and holdings; sessions frozen to an earlier
#: version, or that opted out, keep their original behaviour and receive no block.
FUNDAMENTALS_PROMPT_VERSION = 4

#: First rebalance-prompt version that drives the price-ML direction strategy
#: (seeded by the v5 migration). A session whose frozen prompt version is at least
#: this AND that opted into price-ML attaches a per-ticker learned price-direction
#: advisory block to the agent's candidates and holdings; sessions frozen to an
#: earlier version, or that opted out, keep their original behaviour and receive no
#: block. The block is advisory only — the agent remains long-only.
PRICE_ML_PROMPT_VERSION = 5

#: First rebalance-prompt version that drives the news-sentiment strategy (seeded
#: by the v6 migration). A session whose frozen prompt version is at least this AND
#: that opted into news sentiment attaches a per-ticker recency-weighted news-tone
#: block to the agent's candidates and holdings; sessions frozen to an earlier
#: version, or that opted out, keep their original behaviour and receive no block.
#: The block is advisory only — the agent remains long-only.
NEWS_SENTIMENT_PROMPT_VERSION = 6

#: First rebalance-prompt version carrying the signal-reconciliation guidance (seeded
#: by the v7 migration): how to weigh several optional advisory blocks against each
#: other. Instructions only; no change to which blocks attach or to the output schema.
#: Sessions frozen on an earlier version keep their original instructions.
SIGNAL_RECONCILIATION_PROMPT_VERSION = 7
