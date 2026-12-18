"""add session churn control

Revision ID: e6a8c0d2f4b5
Revises: d5f7b9c1e3a4
Create Date: 2026-12-18 18:00:00.000000

Adds the per-session churn-control opt-in and its three rule values to
``paper_trading_sessions``. Existing sessions are opted out with the defaults.
Additive only.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e6a8c0d2f4b5"
down_revision: str | Sequence[str] | None = "d5f7b9c1e3a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLE = "paper_trading_sessions"


def upgrade() -> None:
    """Add the churn-control columns."""
    op.add_column(
        _TABLE,
        sa.Column(
            "churn_control_enabled",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.add_column(
        _TABLE,
        sa.Column(
            "churn_min_trade_usd", sa.Float(), nullable=False, server_default="100"
        ),
    )
    op.add_column(
        _TABLE,
        sa.Column(
            "churn_drift_band_pct", sa.Float(), nullable=False, server_default="0.02"
        ),
    )
    op.add_column(
        _TABLE,
        sa.Column(
            "churn_min_holding_days",
            sa.Integer(),
            nullable=False,
            server_default="5",
        ),
    )


def downgrade() -> None:
    """Drop the churn-control columns."""
    op.drop_column(_TABLE, "churn_min_holding_days")
    op.drop_column(_TABLE, "churn_drift_band_pct")
    op.drop_column(_TABLE, "churn_min_trade_usd")
    op.drop_column(_TABLE, "churn_control_enabled")
