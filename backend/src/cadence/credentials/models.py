"""ORM models for stored provider keys.

One ``credential_entries`` row per (key set, provider). A key set is a user's
(``owner_user_id``) or the platform's (``owner_user_id`` NULL). The secret values live
only in ``ciphertext`` (a Fernet token of a small JSON payload); ``hint`` keeps the last
four characters of the main key for display.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, LargeBinary, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from cadence.database import Base


class CredentialEntry(Base):
    """One provider's keys in a user's or the platform's key set."""

    __tablename__ = "credential_entries"
    __table_args__ = (
        UniqueConstraint(
            "owner_user_id",
            "provider",
            name="uq_credential_entries_owner_provider",
            postgresql_nulls_not_distinct=True,
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    # NULL = the platform key set.
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    ciphertext: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    hint: Mapped[str] = mapped_column(Text, nullable=False)
    # Web search only: which backend the key belongs to (not secret).
    search_provider: Mapped[str | None] = mapped_column(Text, nullable=True)
    verify_status: Mapped[str] = mapped_column(Text, nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CredentialImport(Base):
    """Marker: the one-time import of the deployment's keys has run."""

    __tablename__ = "credential_import"

    id: Mapped[int] = mapped_column(primary_key=True)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
