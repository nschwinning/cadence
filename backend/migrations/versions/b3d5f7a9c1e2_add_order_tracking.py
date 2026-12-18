"""add order tracking

Revision ID: b3d5f7a9c1e2
Revises: a7c9e1b3d5f2
Create Date: 2026-12-17 12:00:00.000000

Adds ``broker_orders.booked_quantity`` (what the owner booked) and ``settled_at`` (when
the broker's fill became final after booking), backfilling the booked quantity of past
orders from the trades booked against them (0 for administrator orders, NULL when no
trade is found). Creates ``discrepancy_assignments`` with one open assignment per
account, symbol and kind. Additive only.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b3d5f7a9c1e2"
down_revision: str | Sequence[str] | None = "a7c9e1b3d5f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the journal columns, backfill them, and create the assignments table."""
    op.add_column("broker_orders", sa.Column("booked_quantity", sa.Float(), nullable=True))
    op.add_column(
        "broker_orders", sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(
        """
        UPDATE broker_orders bo SET booked_quantity = 0
        WHERE bo.booked_at IS NOT NULL AND bo.owner_kind = 'admin'
        """
    )
    op.execute(
        """
        UPDATE broker_orders bo SET booked_quantity = t.quantity
        FROM (
            SELECT order_id, SUM(quantity) AS quantity FROM paper_trades
            WHERE order_id IS NOT NULL GROUP BY order_id
        ) t
        WHERE bo.booked_at IS NOT NULL AND bo.owner_kind = 'ai_session'
          AND bo.broker_order_id = t.order_id
        """
    )
    op.execute(
        """
        UPDATE broker_orders bo SET booked_quantity = t.quantity
        FROM (
            SELECT order_id, SUM(quantity) AS quantity FROM bot_trades
            WHERE order_id IS NOT NULL GROUP BY order_id
        ) t
        WHERE bo.booked_at IS NOT NULL AND bo.owner_kind = 'bot'
          AND bo.broker_order_id = t.order_id
        """
    )

    op.create_table(
        "discrepancy_assignments",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("account_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("symbol_key", sa.Text(), nullable=False),
        sa.Column("symbol", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("owner_kind", sa.Text(), nullable=False),
        sa.Column("owner_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["account_user_id"],
            ["users.id"],
            name="fk_discrepancy_assignments_account_user_id_users",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name="fk_discrepancy_assignments_created_by_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_discrepancy_assignments_account_user_id",
        "discrepancy_assignments",
        ["account_user_id"],
    )
    op.create_index(
        "uq_discrepancy_assignments_open",
        "discrepancy_assignments",
        ["account_user_id", "symbol_key", "kind"],
        unique=True,
        postgresql_where=sa.text("closed_at IS NULL"),
    )


def downgrade() -> None:
    """Drop the assignments table and the journal columns."""
    op.drop_index("uq_discrepancy_assignments_open", table_name="discrepancy_assignments")
    op.drop_index(
        "ix_discrepancy_assignments_account_user_id", table_name="discrepancy_assignments"
    )
    op.drop_table("discrepancy_assignments")
    op.drop_column("broker_orders", "settled_at")
    op.drop_column("broker_orders", "booked_quantity")
