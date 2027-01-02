"""drop the risk profile of portfolios

Revision ID: b3d5e7f9a1c2
Revises: a2c4e6f8b0d1
Create Date: 2027-01-01 12:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b3d5e7f9a1c2"
down_revision: str | Sequence[str] | None = "a2c4e6f8b0d1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Kind, column, wording with the risk profile, wording without it.
_WORDINGS = (
    ("rebalance", "input_template", "for a {risk_profile} long-only", "for a long-only"),
    ("crypto_rebalance", "input_template", "for the {risk_profile} long-only", "for the long-only"),
    (
        "rebalance",
        "instructions",
        "trades 24/7. Weight any crypto\n  according to the portfolio's risk profile.",
        "trades 24/7.",
    ),
    (
        "crypto_rebalance",
        "instructions",
        "trades 24/7. Weight the\n  sleeve according to the portfolio's risk profile.",
        "trades 24/7.",
    ),
)


def _replace(kind: str, column: str, old: str, new: str) -> None:
    op.get_bind().execute(
        sa.text(
            f"UPDATE rebalance_prompt SET {column} = replace({column}, :old, :new) "
            "WHERE kind = :kind"
        ),
        {"old": old, "new": new, "kind": kind},
    )


def upgrade() -> None:
    for kind, column, with_profile, without_profile in _WORDINGS:
        _replace(kind, column, with_profile, without_profile)
    _check_prompts()
    op.drop_column("portfolios", "risk_profile")
    # The condition also skips a stored JSON null, from which Postgres cannot remove a key.
    op.execute(
        "UPDATE paper_trading_sessions SET metadata = metadata - 'risk_profile' "
        "WHERE metadata ? 'risk_profile'"
    )


def _check_prompts() -> None:
    """Stop if a prompt is worded differently: the AI would read a placeholder nobody fills."""
    unknown = op.get_bind().execute(
        sa.text(
            "SELECT kind, version FROM rebalance_prompt "
            r"WHERE instructions || ' ' || input_template ~* 'risk[_\s]+profile' "
            "ORDER BY kind, version"
        )
    )
    names = [f"{kind} version {version}" for kind, version in unknown]
    if names:
        raise RuntimeError(
            f"these prompts still mention the risk profile: {', '.join(names)}; "
            "remove it from their text before upgrading"
        )


def downgrade() -> None:
    """Restore the prompts and the empty column; the older version then assumes balanced."""
    for kind, column, with_profile, without_profile in _WORDINGS:
        _replace(kind, column, without_profile, with_profile)
    op.add_column(
        "portfolios",
        sa.Column(
            "risk_profile",
            sa.Enum(
                "conservative", "balanced", "aggressive", name="riskprofile", native_enum=False
            ),
            nullable=True,
        ),
    )
