"""add orchestrator idle_retire_days

Revision ID: f1b3d5e7a9c2
Revises: e6a8c0d2f4b5
Create Date: 2026-12-18 18:00:00.000000

Adds ``bot_orchestrators.idle_retire_days``: whole days without a trade after which
an orchestrator retires a flat bot (0 = off). Existing orchestrators get the
default of 14. Additive only.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f1b3d5e7a9c2"
down_revision: str | Sequence[str] | None = "e6a8c0d2f4b5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the idle-retirement threshold column."""
    op.add_column(
        "bot_orchestrators",
        sa.Column(
            "idle_retire_days", sa.Integer(), nullable=False, server_default="14"
        ),
    )


def downgrade() -> None:
    """Drop the idle-retirement threshold column."""
    op.drop_column("bot_orchestrators", "idle_retire_days")
