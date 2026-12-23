"""add backtests

Revision ID: c9e1a3b5d7f8
Revises: b8d0f2a4c6e7
Create Date: 2026-12-23 12:00:00.000000

Runs, results and simulated trades, plus the downloaded price bars and the date ranges
already requested (both shared by all runs and left out of backups).

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c9e1a3b5d7f8"
down_revision: str | Sequence[str] | None = "b8d0f2a4c6e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "historical_bar_days",
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column(
            "bar_size",
            sa.Enum("5Min", "1Hour", "1Day", name="backtestbarsize", native_enum=False),
            nullable=False,
        ),
        sa.Column(
            "feed", sa.Enum("iex", "sip", name="marketdatafeed", native_enum=False), nullable=False
        ),
        sa.Column("trading_day", sa.Date(), nullable=False),
        sa.Column("times", sa.ARRAY(sa.BigInteger()), nullable=False),
        sa.Column("opens", sa.ARRAY(sa.Float()), nullable=False),
        sa.Column("highs", sa.ARRAY(sa.Float()), nullable=False),
        sa.Column("lows", sa.ARRAY(sa.Float()), nullable=False),
        sa.Column("closes", sa.ARRAY(sa.Float()), nullable=False),
        sa.Column("volumes", sa.ARRAY(sa.Float()), nullable=False),
        sa.PrimaryKeyConstraint("symbol", "bar_size", "feed", "trading_day"),
    )
    op.create_table(
        "historical_bar_ranges",
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column(
            "bar_size",
            sa.Enum("5Min", "1Hour", "1Day", name="backtestbarsize", native_enum=False),
            nullable=False,
        ),
        sa.Column(
            "feed", sa.Enum("iex", "sip", name="marketdatafeed", native_enum=False), nullable=False
        ),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("symbol", "bar_size", "feed", "start_date"),
    )
    op.create_table(
        "backtest_runs",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("owner_user_id", sa.UUID(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "running",
                "succeeded",
                "failed",
                "cancelled",
                name="backteststatus",
                native_enum=False,
            ),
            server_default="queued",
            nullable=False,
        ),
        sa.Column("step", sa.Text(), nullable=True),
        sa.Column("combinations_done", sa.Integer(), server_default="0", nullable=False),
        sa.Column("combinations_total", sa.Integer(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("settings", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "coverage", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column(
            "buy_and_hold",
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
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["owner_user_id"], ["users.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_backtest_runs_owner_user_id"), "backtest_runs", ["owner_user_id"], unique=False
    )
    op.create_table(
        "backtest_results",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("preset_key", sa.Text(), nullable=False),
        sa.Column(
            "bar_size",
            sa.Enum("5Min", "1Hour", "1Day", name="backtestbarsize", native_enum=False),
            nullable=False,
        ),
        sa.Column(
            "segment",
            sa.Enum("selection", "test", name="backtestsegment", native_enum=False),
            nullable=False,
        ),
        sa.Column("total_return", sa.Float(), nullable=False),
        sa.Column("max_drawdown", sa.Float(), nullable=False),
        sa.Column("closed_trades", sa.Integer(), nullable=False),
        sa.Column("winner_share", sa.Float(), nullable=True),
        sa.Column("average_trade_bps", sa.Float(), nullable=True),
        sa.Column("profit_factor", sa.Float(), nullable=True),
        sa.Column("median_holding_seconds", sa.Float(), nullable=True),
        sa.Column("time_invested_share", sa.Float(), nullable=True),
        sa.Column("total_cost", sa.Float(), nullable=False),
        sa.Column("open_positions", sa.Integer(), nullable=False),
        sa.Column("drawdown_stopped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("daily_values", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(["run_id"], ["backtest_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id", "preset_key", "bar_size", "segment", name="uq_backtest_result_combination"
        ),
    )
    op.create_table(
        "backtest_trades",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=False), nullable=False),
        sa.Column("result_id", sa.UUID(), nullable=False),
        sa.Column("ticker", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("entry_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_price", sa.Float(), nullable=False),
        sa.Column("entry_reason", sa.Text(), nullable=False),
        sa.Column("exit_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("exit_price", sa.Float(), nullable=True),
        sa.Column("exit_reason", sa.Text(), nullable=True),
        sa.Column("cost", sa.Float(), nullable=False),
        sa.Column("profit", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["result_id"], ["backtest_results.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "idx_backtest_trades_result_ticker",
        "backtest_trades",
        ["result_id", "ticker"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("idx_backtest_trades_result_ticker", table_name="backtest_trades")
    op.drop_table("backtest_trades")
    op.drop_table("backtest_results")
    op.drop_index(op.f("ix_backtest_runs_owner_user_id"), table_name="backtest_runs")
    op.drop_table("backtest_runs")
    op.drop_table("historical_bar_ranges")
    op.drop_table("historical_bar_days")
