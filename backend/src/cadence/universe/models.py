"""SQLAlchemy model of the monthly universe updates. Schema is owned by Alembic."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from cadence.assets.category import UniverseKey
from cadence.database import Base
from cadence.watchlist.models import ChangedStock


class UniverseUpdate(Base):
    """One attempt to align the stocks of a universe with its index."""

    __tablename__ = "universe_updates"

    id: Mapped[int] = mapped_column(primary_key=True)
    universe: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default=UniverseKey.SP500.value,
        server_default=UniverseKey.SP500.value,
    )
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False)
    target_stocks: Mapped[int] = mapped_column(Integer, nullable=False)
    added: Mapped[list[ChangedStock]] = mapped_column(JSONB, nullable=False, default=list)
    removed: Mapped[list[ChangedStock]] = mapped_column(JSONB, nullable=False, default=list)
    moved: Mapped[list[ChangedStock]] = mapped_column(JSONB, nullable=False, default=list)
    # Symbols of the index at a successful update; the watchlist update skips them.
    index_symbols: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
