"""add stored provider keys

Revision ID: f2a4c6e8b0d1
Revises: e1f3a5c7b9d2
Create Date: 2026-11-22 12:00:00.000000

Creates ``credential_entries`` (one encrypted row per key set and provider; a NULL
owner is the platform key set, so the unique constraint treats NULLs as equal) and
``credential_import`` (marker that the one-time import of the deployment's keys ran).
Additive only.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "f2a4c6e8b0d1"
down_revision: str | Sequence[str] | None = "e1f3a5c7b9d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create the key tables."""
    op.create_table(
        "credential_entries",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
        sa.Column("hint", sa.Text(), nullable=False),
        sa.Column("search_provider", sa.Text(), nullable=True),
        sa.Column("verify_status", sa.Text(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["owner_user_id"],
            ["users.id"],
            name="fk_credential_entries_owner_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_user_id",
            "provider",
            name="uq_credential_entries_owner_provider",
            postgresql_nulls_not_distinct=True,
        ),
    )
    op.create_index("ix_credential_entries_owner_user_id", "credential_entries", ["owner_user_id"])
    op.create_table(
        "credential_import",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    """Drop the key tables (stored keys are lost; the .env keys still work)."""
    op.drop_table("credential_import")
    op.drop_index("ix_credential_entries_owner_user_id", table_name="credential_entries")
    op.drop_table("credential_entries")
