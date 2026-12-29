"""The downgrade of the migration that lets bots outlive their assets."""

from pathlib import Path

import pytest
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.orm import Session
from tests.test_strategy_bots_service import _add_asset, _create

from cadence.assets.service import delete_asset

_ALEMBIC_INI = Path(__file__).parents[1] / "alembic.ini"


def _migrate(session: Session, direction: str) -> None:
    script = ScriptDirectory.from_config(Config(str(_ALEMBIC_INI))).get_revision("c6e8a0b2d4f7")
    with Operations.context(MigrationContext.configure(session.connection())):
        getattr(script.module, direction)()


def test_downgrade_names_the_deleted_assets_of_bots_and_changes_nothing(
    db_session: Session,
) -> None:
    asset = _add_asset(db_session, "OLD")
    _create(db_session, tickers=["OLD"])
    delete_asset(db_session, asset.id)

    with pytest.raises(RuntimeError, match=r"bot_symbols refers to deleted assets \(OLD\)"):
        _migrate(db_session, "downgrade")

    assert db_session.scalars(text("SELECT ticker FROM bot_symbols")).all() == ["OLD"]
    assert db_session.scalars(text("SELECT count(*) FROM universe_updates")).one() == 0


def test_downgrade_and_upgrade_keep_the_bots(db_session: Session) -> None:
    asset = _add_asset(db_session, "AAPL")
    _create(db_session, tickers=["AAPL"])

    _migrate(db_session, "downgrade")
    _migrate(db_session, "upgrade")

    assert db_session.scalars(text("SELECT asset_id FROM bot_symbols")).all() == [asset.id]
