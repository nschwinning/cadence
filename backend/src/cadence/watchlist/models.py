"""SQLAlchemy model of the weekly watchlist updates. Schema is owned by Alembic."""

from __future__ import annotations

from datetime import datetime
from typing import TypedDict

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cadence.database import Base


class ChangedStock(TypedDict):
    """A stock an update added or removed, and why."""

    ticker: str
    name: str
    reason: str


class WatchlistUpdate(Base):
    """One attempt to bring the watchlist to its target size."""

    __tablename__ = "watchlist_updates"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    target_size: Mapped[int] = mapped_column(Integer, nullable=False)
    added: Mapped[list[ChangedStock]] = mapped_column(JSONB, nullable=False, default=list)
    removed: Mapped[list[ChangedStock]] = mapped_column(JSONB, nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
