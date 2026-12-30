"""SQLAlchemy 2.0 ORM model for recommendation runs.

Schema is owned by Alembic; this model is the source of truth for autogenerate.
The whole run — request, agent prompt, tool-call count, per-candidate results,
and any failure reason — lives on a single row, with the results kept as a JSONB
breakdown (one entry per candidate).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cadence.assets.category import UniverseKey
from cadence.database import Base
from cadence.recommendations.constants import RunPhase, RunTarget


class RecommendationRun(Base):
    """A single AI asset-recommendation run and its recorded outcome.

    ``requested_categories`` and ``results`` are JSONB. ``results`` is a list of
    ``{"ticker": str, "outcome": str, "detail": str | None}`` objects, one per
    candidate the agent returned. ``prompt`` is the exact text sent to the agent;
    ``tool_call_count`` is how many tool calls the agent made.
    """

    __tablename__ = "recommendation_run"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    # One of cadence.recommendations.constants.RunPhase values.
    status: Mapped[str] = mapped_column(
        String, nullable=False, default=RunPhase.QUEUED.value
    )
    # One of cadence.recommendations.constants.RunTarget values: which bucket the
    # run populates (``universe`` default, or ``watchlist``). Non-nullable with a
    # ``universe`` server default so every existing row is a universe run.
    target: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default=RunTarget.UNIVERSE.value,
        server_default=RunTarget.UNIVERSE.value,
    )
    # The universe a universe run adds to. A watchlist run keeps the watchlist's reference index.
    universe: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default=UniverseKey.SP500.value,
        server_default=UniverseKey.SP500.value,
    )
    # The AI model the run executed on (a cadence.paper_trading.constants.AIModel
    # value). Resolved at create time from the request or the configured default,
    # so every run records which model produced its candidates.
    model: Mapped[str] = mapped_column(String, nullable=False)
    requested_count: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_categories: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True)
    tool_call_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    results: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
