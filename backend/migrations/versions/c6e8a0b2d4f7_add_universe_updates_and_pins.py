"""add universe updates and pins, and let bots outlive their assets

Revision ID: c6e8a0b2d4f7
Revises: a4c6e8f0b2d5
Create Date: 2026-12-28 18:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "c6e8a0b2d4f7"
down_revision: str | Sequence[str] | None = "a4c6e8f0b2d5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BOT_TABLES = ("bot_symbols", "bot_positions")


def upgrade() -> None:
    op.create_table(
        "universe_updates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("target_stocks", sa.Integer(), nullable=False),
        sa.Column("added", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("removed", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("moved", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("index_symbols", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_universe_updates_started_at"), "universe_updates", ["started_at"])
    op.add_column(
        "assets",
        sa.Column("is_pinned", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    for table in BOT_TABLES:
        op.drop_constraint(f"{table}_asset_id_fkey", table, type_="foreignkey")
        op.drop_constraint(f"uq_{table}_session_asset", table, type_="unique")
        op.alter_column(table, "asset_id", existing_type=sa.Integer(), nullable=True)
        op.create_foreign_key(
            f"{table}_asset_id_fkey", table, "assets", ["asset_id"], ["id"], ondelete="SET NULL"
        )
        op.create_unique_constraint(
            f"uq_{table}_session_ticker", table, ["bot_session_id", "ticker"]
        )


def downgrade() -> None:
    for table in BOT_TABLES:
        orphans = (
            op.get_bind()
            .execute(sa.text(f"SELECT DISTINCT ticker FROM {table} WHERE asset_id IS NULL"))
            .scalars()
            .all()
        )
        if orphans:
            raise RuntimeError(
                f"Cannot downgrade: {table} refers to deleted assets "
                f"({', '.join(sorted(orphans))}). Delete those bots first."
            )
    for table in BOT_TABLES:
        op.drop_constraint(f"uq_{table}_session_ticker", table, type_="unique")
        op.drop_constraint(f"{table}_asset_id_fkey", table, type_="foreignkey")
        op.alter_column(table, "asset_id", existing_type=sa.Integer(), nullable=False)
        op.create_foreign_key(
            f"{table}_asset_id_fkey", table, "assets", ["asset_id"], ["id"], ondelete="RESTRICT"
        )
        op.create_unique_constraint(
            f"uq_{table}_session_asset", table, ["bot_session_id", "asset_id"]
        )
    op.drop_column("assets", "is_pinned")
    op.drop_index(op.f("ix_universe_updates_started_at"), table_name="universe_updates")
    op.drop_table("universe_updates")
