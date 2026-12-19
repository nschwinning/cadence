"""re-settle booked orders settled with a stale broker status

Revision ID: a7c9e1b3d5f6
Revises: f1b3d5e7a9c2
Create Date: 2026-12-19 10:00:00.000000

Data repair only. Runs that booked an order which filled while they waited marked the
journal row settled without writing the broker's final status or fill, so the row kept
its submission answer (e.g. ``pending``, filled 0) and showed false fill drift. Such
rows are returned to the settle pass, which records the real fill on the next
reconciliation. Rows with no broker status and administrator orders are left alone.
Downgrade is a no-op.

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7c9e1b3d5f6"
down_revision: str | Sequence[str] | None = "f1b3d5e7a9c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RESETTLE_SQL = """
UPDATE broker_orders
SET settled_at = NULL
WHERE owner_kind <> 'admin'
  AND booked_at IS NOT NULL
  AND settled_at IS NOT NULL
  AND broker_status IS NOT NULL
  AND broker_status NOT IN ('filled', 'cancelled', 'rejected', 'not_found')
"""


def upgrade() -> None:
    """Un-settle booked rows whose stored broker status is not final."""
    op.execute(RESETTLE_SQL)


def downgrade() -> None:
    """Nothing to restore: the stale settled state is not worth recreating."""
