"""put every crypto asset into the Crypto universe

Revision ID: e9a1c3d5f7b0
Revises: d8f0b2c4e6a9
Create Date: 2026-12-30 12:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e9a1c3d5f7b0"
down_revision: str | Sequence[str] | None = "d8f0b2c4e6a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "INSERT INTO asset_lists (asset_id, list) SELECT id, 'crypto' FROM assets "
        "WHERE category = 'crypto' ORDER BY id "
        "ON CONFLICT ON CONSTRAINT uq_asset_lists_asset_list DO NOTHING"
    )


def downgrade() -> None:
    """The older version knows neither the list nor the universe, so remove both names."""
    op.execute("DELETE FROM asset_lists WHERE list = 'crypto'")
    op.execute("DELETE FROM asset_universe_evaluation WHERE universe = 'crypto'")
    op.execute("UPDATE recommendation_run SET universe = 'sp500' WHERE universe = 'crypto'")
