"""make the session model optional

Revision ID: e2a4c6d8f0b3
Revises: d1f3b5c7e9a2
Create Date: 2026-12-24 18:00:00.000000

Rules-based portfolios run without an AI model. The server default goes too: it would fill in a
model for them. The column also gets wider: 12 characters could not hold the Claude model names.

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e2a4c6d8f0b3"
down_revision: str | Sequence[str] | None = "d1f3b5c7e9a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "paper_trading_sessions",
        "model",
        existing_type=sa.String(),
        type_=sa.String(length=32),
        nullable=True,
        server_default=None,
    )


def downgrade() -> None:
    without_model = op.get_bind().scalar(
        sa.text("SELECT count(*) FROM paper_trading_sessions WHERE model IS NULL")
    )
    if without_model:
        raise RuntimeError(
            f"{without_model} rules-based portfolio(s) have no AI model, which the previous "
            "release cannot read. Close and remove them before downgrading."
        )
    # The width stays: a stored Claude model name would not fit the old one.
    op.alter_column(
        "paper_trading_sessions",
        "model",
        existing_type=sa.String(length=32),
        nullable=False,
        server_default="gpt-5-mini",
    )
