"""add bot tick decisions

Revision ID: b8d0f2a4c6e7
Revises: a7c9e1b3d5f6
Create Date: 2026-12-20 10:00:00.000000

One row per active bot per tick recording, per traded symbol and open position, what
the tick decided and why. Kept for a week (pruned by the daily bot snapshot job).

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b8d0f2a4c6e7"
down_revision: str | Sequence[str] | None = "a7c9e1b3d5f6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "bot_tick_decisions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("bot_session_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ticked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("skipped", sa.Boolean(), nullable=False),
        sa.Column(
            "outcome_counts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "items",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["bot_session_id"], ["bot_sessions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_bot_tick_decisions_session_time",
        "bot_tick_decisions",
        ["bot_session_id", "ticked_at"],
    )
    op.create_index(
        "idx_bot_tick_decisions_ticked_at", "bot_tick_decisions", ["ticked_at"]
    )


def downgrade() -> None:
    op.drop_index("idx_bot_tick_decisions_ticked_at", table_name="bot_tick_decisions")
    op.drop_index(
        "idx_bot_tick_decisions_session_time", table_name="bot_tick_decisions"
    )
    op.drop_table("bot_tick_decisions")
