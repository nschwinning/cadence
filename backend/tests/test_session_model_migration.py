"""The migration that makes a session's AI model optional, run inside the test transaction."""

from pathlib import Path

import pytest
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.orm import Session

from cadence.paper_trading import service as paper_service
from cadence.paper_trading.constants import Benchmark
from cadence.portfolios import service as portfolios_service

_ALEMBIC_INI = Path(__file__).parents[1] / "alembic.ini"
_REVISION = "e2a4c6d8f0b3"


def _migrate(session: Session, direction: str) -> None:
    script = ScriptDirectory.from_config(Config(str(_ALEMBIC_INI))).get_revision(_REVISION)
    context = MigrationContext.configure(session.connection())
    with Operations.context(context):
        getattr(script.module, direction)()


def _create_session(session: Session, name: str, model: str | None) -> None:
    portfolio = portfolios_service.create_portfolio(
        session, name=name, stocks=[], allow_empty=True
    )
    paper_service.create_session(
        session,
        portfolio_id=portfolio.id,
        strategy_key="ai_buy_hold",
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        benchmark=Benchmark.SP500,
        model=model,
    )


def _stored_models(session: Session) -> list[str | None]:
    return list(session.scalars(text("SELECT model FROM paper_trading_sessions")))


def test_downgrade_refuses_while_a_session_has_no_model(db_session: Session) -> None:
    _create_session(db_session, "Rules", None)

    with pytest.raises(RuntimeError, match="1 rules-based portfolio"):
        _migrate(db_session, "downgrade")

    assert _stored_models(db_session) == [None]


def test_downgrade_and_upgrade_keep_existing_models(db_session: Session) -> None:
    _create_session(db_session, "AI", "gpt-5.6-luna")

    _migrate(db_session, "downgrade")
    _migrate(db_session, "upgrade")

    assert _stored_models(db_session) == ["gpt-5.6-luna"]
