"""widen the series of portfolio backtest results

Revision ID: f3b5d7e9a1c4
Revises: e2a4c6d8f0b3
Create Date: 2026-12-25 12:00:00.000000

The names of the weekly and daily simulations are longer than the 18 characters of the first eight.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f3b5d7e9a1c4"
down_revision: str | Sequence[str] | None = "e2a4c6d8f0b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

def upgrade() -> None:
    op.alter_column(
        "portfolio_backtest_results",
        "series",
        existing_type=sa.String(length=18),
        type_=sa.String(length=31),
        existing_nullable=False,
    )


def downgrade() -> None:
    too_long = op.get_bind().scalar(
        sa.text(
            "SELECT count(DISTINCT run_id) FROM portfolio_backtest_results "
            "WHERE length(series) > 18"
        )
    )
    if too_long:
        raise RuntimeError(
            f"{too_long} portfolio backtest run(s) have weekly and daily simulations, which the "
            "previous release cannot read. Delete these runs before downgrading."
        )
    op.alter_column(
        "portfolio_backtest_results",
        "series",
        existing_type=sa.String(length=31),
        type_=sa.String(length=18),
        existing_nullable=False,
    )
