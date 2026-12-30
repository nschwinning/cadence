"""let a stock be in several lists and add the universe to everything that has one

Revision ID: d8f0b2c4e6a9
Revises: c6e8a0b2d4f7
Create Date: 2026-12-29 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d8f0b2c4e6a9"
down_revision: str | Sequence[str] | None = "c6e8a0b2d4f7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UNIVERSE_TABLES = (
    "universe_updates",
    "asset_universe_evaluation",
    "recommendation_run",
    "paper_trading_sessions",
)
OLD_TARGET_KEY = "universe_target_stocks"
NEW_TARGET_KEY = "universe_target_stocks_sp500"


def upgrade() -> None:
    op.create_table(
        "asset_lists",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("asset_id", sa.Integer(), nullable=False),
        sa.Column("list", sa.String(), nullable=False),
        sa.Column("is_pinned", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("removal_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["asset_id"], ["assets.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("asset_id", "list", name="uq_asset_lists_asset_list"),
    )
    op.create_index(op.f("ix_asset_lists_list"), "asset_lists", ["list"])
    op.execute(
        "INSERT INTO asset_lists (asset_id, list, is_pinned, removal_requested_at) "
        "SELECT id, CASE membership WHEN 'watchlist' THEN 'watchlist' ELSE 'sp500' END, "
        "is_pinned, removal_requested_at FROM assets WHERE category <> 'crypto' ORDER BY id"
    )
    op.drop_index(op.f("ix_assets_membership"), table_name="assets")
    op.drop_column("assets", "membership")
    op.drop_column("assets", "is_pinned")
    op.drop_column("assets", "removal_requested_at")

    for table in UNIVERSE_TABLES:
        op.add_column(
            table, sa.Column("universe", sa.String(), server_default="sp500", nullable=False)
        )
    op.create_unique_constraint(
        "uq_asset_universe_evaluation_universe", "asset_universe_evaluation", ["universe"]
    )
    _rename_setting(OLD_TARGET_KEY, NEW_TARGET_KEY)


def downgrade() -> None:
    connection = op.get_bind()
    stocks = connection.scalar(
        sa.text("SELECT count(*) FROM asset_lists WHERE list = 'sp_midcap_400'")
    )
    portfolios = connection.scalar(
        sa.text("SELECT count(*) FROM paper_trading_sessions WHERE universe = 'sp_midcap_400'")
    )
    if stocks or portfolios:
        raise RuntimeError(
            f"Cannot downgrade: the S&P MidCap 400 universe has {stocks} stocks and "
            f"{portfolios} portfolios. Remove them first."
        )

    _rename_setting(NEW_TARGET_KEY, OLD_TARGET_KEY)
    op.execute("DELETE FROM app_settings WHERE key = 'universe_target_stocks_sp_midcap_400'")
    op.execute("DELETE FROM universe_updates WHERE universe = 'sp_midcap_400'")
    op.execute("DELETE FROM asset_universe_evaluation WHERE universe = 'sp_midcap_400'")
    op.drop_constraint(
        "uq_asset_universe_evaluation_universe", "asset_universe_evaluation", type_="unique"
    )
    for table in UNIVERSE_TABLES:
        op.drop_column(table, "universe")

    op.add_column(
        "assets",
        sa.Column("membership", sa.String(), server_default="universe", nullable=False),
    )
    op.add_column(
        "assets", sa.Column("is_pinned", sa.Boolean(), server_default=sa.false(), nullable=False)
    )
    op.add_column(
        "assets", sa.Column("removal_requested_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(op.f("ix_assets_membership"), "assets", ["membership"])
    # The S&P 500 is written last: it wins for a stock that is just leaving the watchlist.
    for asset_list, membership in (("watchlist", "watchlist"), ("sp500", "universe")):
        op.execute(
            f"UPDATE assets SET membership = '{membership}', is_pinned = asset_lists.is_pinned, "
            "removal_requested_at = asset_lists.removal_requested_at FROM asset_lists "
            f"WHERE asset_lists.asset_id = assets.id AND asset_lists.list = '{asset_list}'"
        )
    op.drop_index(op.f("ix_asset_lists_list"), table_name="asset_lists")
    op.drop_table("asset_lists")


def _rename_setting(old: str, new: str) -> None:
    op.execute(
        sa.text("UPDATE app_settings SET key = :new WHERE key = :old").bindparams(new=new, old=old)
    )
