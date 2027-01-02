"""Enums for the paper-trading capability.

``ScheduleMode`` values mirror trading-bot exactly (upper-cased). Trade side and
order status reuse the broker vocabulary (:mod:`cadence.broker.models`) so a
recorded paper trade lines up with the broker fills it came from.
"""

from __future__ import annotations

from enum import StrEnum

from cadence.broker.models import OrderStatus


class ScheduleMode(StrEnum):
    """How a paper-trading session is run automatically.

    - ``MANUAL``: no automatic runs; only explicit user actions touch it.
    - ``SCHEDULED``: run by the periodic intraday signal-scan cron.
    - ``DAILY_REBALANCING``: rebalanced once per weekday morning by the AI
      rebalance cron (AI buy-and-hold portfolios opting into daily rebalancing).
    - ``WEEKLY_REBALANCING`` / ``MONTHLY_REBALANCING``: enrolled in the same AI
      rebalance cron as ``DAILY_REBALANCING`` but due only once per ISO week / per
      calendar month (a calendar-boundary due-check, evaluated in US/Eastern).

    The column storing this value is a non-native string enum, so adding members
    needs no database migration.
    """

    MANUAL = "MANUAL"
    SCHEDULED = "SCHEDULED"
    DAILY_REBALANCING = "DAILY_REBALANCING"
    WEEKLY_REBALANCING = "WEEKLY_REBALANCING"
    MONTHLY_REBALANCING = "MONTHLY_REBALANCING"


class RebalanceCadence(StrEnum):
    """User-facing rebalance cadence chosen at build and frozen on the session.

    The member *value* is the stable identifier the API accepts and returns; each
    maps to exactly one rebalancing :class:`ScheduleMode` the cron fans out over
    (see :data:`REBALANCING_SCHEDULE_MODES`).
    """

    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"


#: Cadence → the rebalancing ``ScheduleMode`` persisted on a session.
_CADENCE_TO_SCHEDULE_MODE: dict[RebalanceCadence, ScheduleMode] = {
    RebalanceCadence.DAILY: ScheduleMode.DAILY_REBALANCING,
    RebalanceCadence.WEEKLY: ScheduleMode.WEEKLY_REBALANCING,
    RebalanceCadence.MONTHLY: ScheduleMode.MONTHLY_REBALANCING,
}

#: Inverse of :data:`_CADENCE_TO_SCHEDULE_MODE`, keyed by the mode's string value.
_SCHEDULE_MODE_TO_CADENCE: dict[str, RebalanceCadence] = {
    mode.value: cadence for cadence, mode in _CADENCE_TO_SCHEDULE_MODE.items()
}

#: The scheduling modes the AI rebalance cron fans out over. A session in any of
#: these is "enrolled" in rebalancing; the per-cadence due-check decides whether a
#: given run is due (see ``cadence.ai_portfolio.scheduling``).
REBALANCING_SCHEDULE_MODES: frozenset[str] = frozenset(
    mode.value for mode in _CADENCE_TO_SCHEDULE_MODE.values()
)


def cadence_to_schedule_mode(cadence: str) -> ScheduleMode:
    """Map a user-facing cadence string to its rebalancing ``ScheduleMode``.

    An unrecognized value falls back to daily, so a malformed or legacy cadence is
    treated as daily rather than rejected here (the API layer validates the enum).
    """
    try:
        return _CADENCE_TO_SCHEDULE_MODE[RebalanceCadence(cadence)]
    except ValueError:
        return ScheduleMode.DAILY_REBALANCING


def schedule_mode_to_cadence(mode: str) -> RebalanceCadence:
    """Map a stored ``schedule_mode`` value to its user-facing cadence.

    Any non-rebalancing or legacy mode (``MANUAL``/``SCHEDULED``/an unknown value)
    reads as daily, so the session read model always surfaces a cadence.
    """
    return _SCHEDULE_MODE_TO_CADENCE.get(mode, RebalanceCadence.DAILY)


class SessionStatus(StrEnum):
    """Lifecycle status of a paper-trading session."""

    ACTIVE = "active"
    PAUSED = "paused"
    STOPPED = "stopped"


class RunStatus(StrEnum):
    """Outcome of a single session run."""

    SUCCESS = "success"
    FAILURE = "failure"


class Benchmark(StrEnum):
    """A market benchmark index a paper-trading session can be compared against.

    The member *value* is the stable identifier persisted on a session and used in
    the API; :data:`BENCHMARK_DISPLAY_NAMES` maps it to a human-readable name and
    :data:`BENCHMARK_SYMBOLS` to the market-data symbol the system fetches. Sessions
    store the identifier, never the raw symbol, so the symbol mapping can change
    without touching stored data. All catalog entries are **price-return** index
    tickers (dividends excluded): the session valuation does not credit dividends
    either, so a price-return comparison is apples-to-apples.
    """

    SP500 = "SP500"
    DJIA = "DJIA"
    NYSE_COMPOSITE = "NYSE_COMPOSITE"
    NASDAQ_COMPOSITE = "NASDAQ_COMPOSITE"
    NASDAQ_100 = "NASDAQ_100"
    RUSSELL_2000 = "RUSSELL_2000"
    SP100 = "SP100"
    SP_MIDCAP_400 = "SP_MIDCAP_400"
    SP_SMALLCAP_600 = "SP_SMALLCAP_600"
    WILSHIRE_5000 = "WILSHIRE_5000"


#: Human-readable display name per benchmark, surfaced in the UI catalog.
BENCHMARK_DISPLAY_NAMES: dict[Benchmark, str] = {
    Benchmark.SP500: "S&P 500",
    Benchmark.DJIA: "Dow Jones Industrial Average",
    Benchmark.NYSE_COMPOSITE: "NYSE Composite",
    Benchmark.NASDAQ_COMPOSITE: "Nasdaq Composite",
    Benchmark.NASDAQ_100: "Nasdaq-100",
    Benchmark.RUSSELL_2000: "Russell 2000",
    Benchmark.SP100: "S&P 100",
    Benchmark.SP_MIDCAP_400: "S&P MidCap 400",
    Benchmark.SP_SMALLCAP_600: "S&P SmallCap 600",
    Benchmark.WILSHIRE_5000: "Wilshire 5000",
}

#: Market-data (yfinance) symbol the ingestion job fetches per benchmark.
BENCHMARK_SYMBOLS: dict[Benchmark, str] = {
    Benchmark.SP500: "^GSPC",
    Benchmark.DJIA: "^DJI",
    Benchmark.NYSE_COMPOSITE: "^NYA",
    Benchmark.NASDAQ_COMPOSITE: "^IXIC",
    Benchmark.NASDAQ_100: "^NDX",
    Benchmark.RUSSELL_2000: "^RUT",
    Benchmark.SP100: "^OEX",
    Benchmark.SP_MIDCAP_400: "^MID",
    Benchmark.SP_SMALLCAP_600: "^SP600",
    Benchmark.WILSHIRE_5000: "^W5000",
}


def benchmark_display_name(benchmark: Benchmark) -> str:
    """Return the human-readable display name for ``benchmark``."""
    return BENCHMARK_DISPLAY_NAMES[benchmark]


def benchmark_symbol(benchmark: Benchmark) -> str:
    """Return the market-data symbol the system fetches for ``benchmark``."""
    return BENCHMARK_SYMBOLS[benchmark]


class AIModel(StrEnum):
    """An AI model a paper-trading session's AI runs can execute on.

    The member *value* is the stable identifier persisted on a session and on each
    AI-portfolio event, and sent to the OpenAI agent as the model name;
    :data:`AI_MODEL_DISPLAY_NAMES` maps it to a human-readable name for the UI
    catalog. A session freezes one model for its lifetime so its results are
    attributable to a single model. The catalog is a fixed, server-defined list;
    extend it by adding members here (and a display name below).

    The member value is also the alias the LiteLLM model-gateway (when enabled)
    maps to a provider: ``gpt-*`` route to OpenAI and ``claude-*`` to Anthropic.
    The Claude entries are models on LiteLLM's native structured-output path, so
    the agent factory's mandatory Pydantic ``output_type`` contract holds for runs
    on them. The column storing this value is a non-native string enum, so adding
    members needs no database migration.
    """

    GPT_5_MINI = "gpt-5-mini"
    GPT_5_6_LUNA = "gpt-5.6-luna"
    GPT_6_LUNA = "gpt-6-luna"
    CLAUDE_SONNET_5_5 = "claude-sonnet-5-5"
    CLAUDE_OPUS_5_5 = "claude-opus-5-5"
    CLAUDE_HAIKU_4_5 = "claude-haiku-4-5"


#: Models the provider has retired. They stay catalog members (existing sessions,
#: events and the column default reference them) but cannot be chosen for a build
#: or as a migration target. The configured default model must never be listed.
RETIRED_AI_MODELS: frozenset[AIModel] = frozenset({AIModel.GPT_5_MINI})


def is_retired_model(model: str | None) -> bool:
    """Whether ``model`` (a catalog id) is a retired catalog member."""
    try:
        return model is not None and AIModel(model) in RETIRED_AI_MODELS
    except ValueError:
        return False


#: Human-readable display name per AI model, surfaced in the UI catalog.
AI_MODEL_DISPLAY_NAMES: dict[AIModel, str] = {
    AIModel.GPT_5_MINI: "GPT-5 Mini",
    AIModel.GPT_5_6_LUNA: "GPT-5.6 Luna",
    AIModel.GPT_6_LUNA: "GPT-6 Luna",
    AIModel.CLAUDE_SONNET_5_5: "Claude Sonnet 5.5",
    AIModel.CLAUDE_OPUS_5_5: "Claude Opus 5.5",
    AIModel.CLAUDE_HAIKU_4_5: "Claude Haiku 4.5",
}


def ai_model_display_name(model: AIModel) -> str:
    """Return the human-readable display name for ``model``."""
    return AI_MODEL_DISPLAY_NAMES[model]


#: Default trade side/status come from the broker vocabulary; imported here for
#: convenience so the paper-trading layer has a single enums module.
DEFAULT_ORDER_STATUS = "filled"
DEFAULT_RUN_TRIGGER = "scheduled"

#: ``signal_type`` stamped on a paper trade produced by the automatic hard
#: stop-loss, and the ``SessionRun`` trigger recorded for a stop-loss scan run.
#: ``signal_type`` and the run trigger are free-text columns (not enums), so these
#: are the canonical string constants that identify stop-loss activity — distinct
#: from AI build/rebalance signal types — on trades and runs.
STOP_LOSS_SIGNAL_TYPE = "stop_loss"
STOP_LOSS_RUN_TRIGGER = "stop_loss"

#: The same pair for selling a stock that was removed from the watchlist.
WATCHLIST_REMOVAL_SIGNAL_TYPE = "watchlist_removal"
WATCHLIST_REMOVAL_RUN_TRIGGER = "watchlist_removal"

#: The same pair for selling a stock that was removed from the universe.
UNIVERSE_REMOVAL_SIGNAL_TYPE = "universe_removal"
UNIVERSE_REMOVAL_RUN_TRIGGER = "universe_removal"

#: Order statuses that will never change again, so reconciliation stops
#: re-querying them. Mirrors :attr:`cadence.broker.models.Order.is_complete`;
#: ``submitted``, ``pending``, and ``partially_filled`` remain non-terminal.
TERMINAL_ORDER_STATUSES = frozenset(
    {
        OrderStatus.FILLED.value,
        OrderStatus.CANCELLED.value,
        OrderStatus.REJECTED.value,
    }
)

#: Trading days per year used to annualise the daily-return Sharpe ratio
#: (``sharpe × √252``). The conventional US-equity trading-day count.
SHARPE_TRADING_DAYS_PER_YEAR = 252

#: Minimum number of daily returns a session needs before its Sharpe ratio is
#: reported. Below this the sample is too small to be meaningful, so the ratio is
#: withheld (``None``) and the UI shows "not yet available". ~20 ≈ one trading
#: month.
SHARPE_MIN_RETURNS = 20
