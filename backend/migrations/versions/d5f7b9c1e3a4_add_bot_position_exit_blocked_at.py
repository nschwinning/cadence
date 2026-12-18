"""add bot position exit_blocked_at

Revision ID: d5f7b9c1e3a4
Revises: c4e6a8b0d2f3
Create Date: 2026-12-18 12:00:00.000000

Adds the nullable ``bot_positions.exit_blocked_at`` timestamp marking a position
whose exit was refused because the account held less than the bot's quantity.
Additive only.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d5f7b9c1e3a4"
down_revision: str | Sequence[str] | None = "c4e6a8b0d2f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the exit-blocked marker column."""
    op.add_column(
        "bot_positions",
        sa.Column("exit_blocked_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    """Drop the exit-blocked marker column."""
    op.drop_column("bot_positions", "exit_blocked_at")
