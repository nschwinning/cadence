"""The migrations of the universes and their assets, down and up again."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from tests.asset_list_fixtures import MARKED_AT, add_portfolio, entry_in, mark
from tests.backtest_fixtures import add_stock
from tests.test_strategy_bots_service import _add_asset, _create

from cadence.assets.category import UniverseKey
from cadence.assets.service import delete_asset
from cadence.platform_settings.service import get_universe_target, set_universe_target
from cadence.recommendations.models import RecommendationRun
from cadence.universe.models import UniverseUpdate

_ALEMBIC_INI = Path(__file__).parents[1] / "alembic.ini"


_BOTS_OUTLIVE_ASSETS = "c6e8a0b2d4f7"
_ASSET_LISTS = "d8f0b2c4e6a9"
_CRYPTO_LIST = "e9a1c3d5f7b0"
_NO_EVALUATION = "a2c4e6f8b0d1"


_INSERT_EVALUATION = text(
    "INSERT INTO asset_universe_evaluation "
    "(universe, narrative, strengths, concerns, suggestions, fingerprint) "
    "VALUES (:universe, 'Fine.', '[]', '[]', '[]', 'x')"
)


def _migrate(session: Session, direction: str, *revisions: str) -> None:
    scripts = ScriptDirectory.from_config(Config(str(_ALEMBIC_INI)))
    session.flush()
    with Operations.context(MigrationContext.configure(session.connection())):
        for revision in revisions:
            getattr(scripts.get_revision(revision).module, direction)()


def test_downgrade_names_the_deleted_assets_of_bots_and_changes_nothing(
    db_session: Session,
) -> None:
    asset = _add_asset(db_session, "OLD")
    _create(db_session, tickers=["OLD"])
    delete_asset(db_session, asset.id)

    _migrate(db_session, "downgrade", _NO_EVALUATION, _CRYPTO_LIST, _ASSET_LISTS)
    with pytest.raises(RuntimeError, match=r"bot_symbols refers to deleted assets \(OLD\)"):
        _migrate(db_session, "downgrade", _BOTS_OUTLIVE_ASSETS)

    assert db_session.scalars(text("SELECT ticker FROM bot_symbols")).all() == ["OLD"]
    assert db_session.scalars(text("SELECT count(*) FROM universe_updates")).one() == 0


def test_downgrade_and_upgrade_keep_the_bots(db_session: Session) -> None:
    asset = _add_asset(db_session, "AAPL")
    _create(db_session, tickers=["AAPL"])

    revisions = [_BOTS_OUTLIVE_ASSETS, _ASSET_LISTS, _CRYPTO_LIST, _NO_EVALUATION]
    _migrate(db_session, "downgrade", *reversed(revisions))
    _migrate(db_session, "upgrade", *revisions)

    assert db_session.scalars(text("SELECT asset_id FROM bot_symbols")).all() == [asset.id]


def _rows(session: Session, statement: str) -> list[tuple[Any, ...]]:
    return [tuple(row) for row in session.execute(text(statement))]


_LISTS = (
    "SELECT ticker, list, asset_lists.is_pinned, asset_lists.removal_requested_at "
    "FROM asset_lists JOIN assets ON assets.id = asset_id ORDER BY ticker, list"
)
_OLD_COLUMNS = (
    "SELECT ticker, membership, is_pinned, removal_requested_at FROM assets ORDER BY ticker"
)


def _store_one_asset_of_each_kind(session: Session) -> None:
    for ticker in ("KEEP", "LEAVE", "PIN"):
        add_stock(session, ticker)
    entry_in(session, "PIN").is_pinned = True
    mark(session, "LEAVE")
    add_stock(session, "WATCH", "watchlist")
    _add_asset(session, "BTC-USD", category="crypto")


def test_every_asset_is_carried_over_in_both_directions(db_session: Session) -> None:
    _store_one_asset_of_each_kind(db_session)

    _migrate(db_session, "downgrade", _NO_EVALUATION, _CRYPTO_LIST, _ASSET_LISTS)
    assert _rows(db_session, _OLD_COLUMNS) == [
        ("BTC-USD", "universe", False, None),
        ("KEEP", "universe", False, None),
        ("LEAVE", "universe", False, MARKED_AT),
        ("PIN", "universe", True, None),
        ("WATCH", "watchlist", False, None),
    ]

    _migrate(db_session, "upgrade", _ASSET_LISTS, _CRYPTO_LIST)
    assert _rows(db_session, _LISTS) == [
        ("BTC-USD", "crypto", False, None),
        ("KEEP", "sp500", False, None),
        ("LEAVE", "sp500", False, MARKED_AT),
        ("PIN", "sp500", True, None),
        ("WATCH", "watchlist", False, None),
    ]


def test_everything_from_before_belongs_to_the_sp500(db_session: Session) -> None:
    set_universe_target(db_session, UniverseKey.SP500, 130, updated_by=None)
    add_portfolio(db_session)
    db_session.add_all(
        [
            UniverseUpdate(status="succeeded", started_at=MARKED_AT, target_stocks=130),
            RecommendationRun(model="gpt-5.6-luna", requested_count=5, requested_categories=[]),
        ]
    )

    _migrate(db_session, "downgrade", _NO_EVALUATION)
    db_session.execute(_INSERT_EVALUATION, {"universe": "sp500"})
    _migrate(db_session, "downgrade", _CRYPTO_LIST, _ASSET_LISTS)
    _migrate(db_session, "upgrade", _ASSET_LISTS, _CRYPTO_LIST)

    for table in (
        "universe_updates",
        "asset_universe_evaluation",
        "recommendation_run",
        "paper_trading_sessions",
    ):
        assert _rows(db_session, f"SELECT universe FROM {table}") == [("sp500",)], table
    db_session.expire_all()
    target = get_universe_target(db_session, UniverseKey.SP500)
    assert target is not None and target.stocks == 130


@pytest.mark.parametrize("kind", ["stock", "portfolio"])
def test_downgrade_is_refused_while_the_midcap_universe_is_used(
    db_session: Session, kind: str
) -> None:
    if kind == "stock":
        add_stock(db_session, "WSM", "sp_midcap_400")
    else:
        add_portfolio(db_session, universe=UniverseKey.SP_MIDCAP_400)

    _migrate(db_session, "downgrade", _NO_EVALUATION, _CRYPTO_LIST)
    with pytest.raises(RuntimeError, match="the S&P MidCap 400 universe has"):
        _migrate(db_session, "downgrade", _ASSET_LISTS)

    assert db_session.scalars(text("SELECT count(*) FROM asset_lists")).one() == (kind == "stock")


def test_only_crypto_gains_and_loses_the_crypto_list(db_session: Session) -> None:
    _store_one_asset_of_each_kind(db_session)
    before = _rows(db_session, _LISTS)
    crypto = ("BTC-USD", "crypto", False, None)
    assert crypto in before

    _migrate(db_session, "downgrade", _NO_EVALUATION, _CRYPTO_LIST)
    assert _rows(db_session, _LISTS) == [row for row in before if row != crypto]

    _migrate(db_session, "upgrade", _CRYPTO_LIST)
    assert _rows(db_session, _LISTS) == before


def test_downgrade_leaves_no_evaluation_or_run_of_the_crypto_universe(db_session: Session) -> None:
    for universe in ("sp500", "crypto"):
        db_session.add(
            RecommendationRun(
                universe=universe, model="m", requested_count=1, requested_categories=[]
            )
        )
    _migrate(db_session, "downgrade", _NO_EVALUATION)
    for universe in ("sp500", "crypto"):
        db_session.execute(_INSERT_EVALUATION, {"universe": universe})

    _migrate(db_session, "downgrade", _CRYPTO_LIST)

    assert _rows(db_session, "SELECT universe FROM asset_universe_evaluation") == [("sp500",)]
    assert _rows(db_session, "SELECT universe FROM recommendation_run") == [("sp500",)] * 2


def test_evaluations_are_deleted_and_the_older_version_gets_an_empty_table(
    db_session: Session,
) -> None:
    exists = "SELECT to_regclass('asset_universe_evaluation') IS NOT NULL"
    assert _rows(db_session, exists) == [(False,)]

    _migrate(db_session, "downgrade", _NO_EVALUATION)
    db_session.execute(_INSERT_EVALUATION, {"universe": "sp500"})
    with pytest.raises(IntegrityError), db_session.begin_nested():
        db_session.execute(_INSERT_EVALUATION, {"universe": "sp500"})

    _migrate(db_session, "upgrade", _NO_EVALUATION)
    assert _rows(db_session, exists) == [(False,)]
    _migrate(db_session, "downgrade", _NO_EVALUATION)
    assert _rows(db_session, "SELECT count(*) FROM asset_universe_evaluation") == [(0,)]
