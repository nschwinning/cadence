"""add portfolio backtests

Revision ID: d1f3b5c7e9a2
Revises: c9e1a3b5d7f8
Create Date: 2026-12-24 12:00:00.000000

The kind of a backtest run (existing runs are bot runs) and the results of portfolio runs.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "d1f3b5c7e9a2"
down_revision: str | Sequence[str] | None = "c9e1a3b5d7f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "backtest_runs",
        sa.Column(
            "kind",
            sa.Enum("bots", "portfolio", name="backtestkind", native_enum=False),
            server_default="bots",
            nullable=False,
        ),
    )
    op.create_table(
        "portfolio_backtest_results",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column(
            "series",
            sa.Enum(
                "main",
                "broader",
                "shorter_lookback",
                "without_indicators",
                "equal_weight",
                "spy",
                "main_10bps",
                "equal_weight_10bps",
                name="portfolioseries",
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("figures", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("daily_values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("rankings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("orders", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["backtest_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", "series", name="uq_portfolio_backtest_result_series"),
    )


def downgrade() -> None:
    op.drop_table("portfolio_backtest_results")
    # A portfolio run cannot be read by the previous release.
    op.execute("DELETE FROM backtest_runs WHERE kind = 'portfolio'")
    op.drop_column("backtest_runs", "kind")
