"""drop the AI evaluations of the universes

Revision ID: a2c4e6f8b0d1
Revises: e9a1c3d5f7b0
Create Date: 2026-12-31 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a2c4e6f8b0d1"
down_revision: str | Sequence[str] | None = "e9a1c3d5f7b0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("asset_universe_evaluation")


def downgrade() -> None:
    """Create the table empty; the older version generates a missing evaluation by itself."""
    op.create_table(
        "asset_universe_evaluation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("narrative", sa.Text(), nullable=False),
        sa.Column("strengths", postgresql.JSONB(), nullable=False),
        sa.Column("concerns", postgresql.JSONB(), nullable=False),
        sa.Column("suggestions", postgresql.JSONB(), nullable=False),
        sa.Column("fingerprint", sa.String(), nullable=False),
        sa.Column("model", sa.String(), nullable=True),
        sa.Column(
            "generated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("universe", sa.String(), server_default="sp500", nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("universe", name="uq_asset_universe_evaluation_universe"),
    )
