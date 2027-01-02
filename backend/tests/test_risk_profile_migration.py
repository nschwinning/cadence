"""The migration that removes the risk profile, with the prompts as older migrations seeded them."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import JSON, delete, select, text
from sqlalchemy.orm import Session
from tests.asset_list_fixtures import add_portfolio
from tests.test_universe_migration import _ALEMBIC_INI, _migrate

from cadence.ai_portfolio.models import RebalancePrompt

_REVISION = "b3d5e7f9a1c2"
_SEEDS = {
    ("rebalance", 1): ("a1d4e7c2b9f8", "_SEED"),
    ("rebalance", 2): ("d4b7e2f9a1c6", "_V2"),
    ("rebalance", 3): ("a7b8c9d0e1f2", "_V3"),
    ("rebalance", 4): ("e8f3a1c5d2b4", "_V4"),
    ("rebalance", 5): ("b3d5f7a9c1e3", "_V5"),
    ("rebalance", 6): ("d7a9c2e4f6b8", "_V6"),
    ("rebalance", 7): ("9b2e4c6d8f01", "_V7"),
    ("crypto_rebalance", 1): ("b5f1a2c3d4e6", "_CRYPTO_V1"),
}

type Prompts = dict[tuple[str, int], tuple[str, str]]


def _seeded_prompts() -> Prompts:
    scripts = ScriptDirectory.from_config(Config(str(_ALEMBIC_INI)))
    modules = {key: (scripts.get_revision(rev).module, name) for key, (rev, name) in _SEEDS.items()}
    return {
        key: (getattr(module, f"{name}_INSTRUCTIONS"), getattr(module, f"{name}_INPUT_TEMPLATE"))
        for key, (module, name) in modules.items()
    }


def _stored_prompts(session: Session) -> Prompts:
    session.expire_all()
    return {
        (prompt.kind, prompt.version): (prompt.instructions, prompt.input_template)
        for prompt in session.scalars(select(RebalancePrompt))
    }


def _words(prompt: tuple[str, str]) -> str:
    return " ".join(" ".join(prompt).split())


@pytest.fixture
def old_database(db_session: Session) -> Iterator[Session]:
    """The schema and the prompts as they were before the migration."""
    _migrate(db_session, "downgrade", _REVISION)
    db_session.execute(delete(RebalancePrompt))
    for (kind, version), (instructions, input_template) in _seeded_prompts().items():
        db_session.add(
            RebalancePrompt(
                kind=kind,
                version=version,
                instructions=instructions,
                input_template=input_template,
            )
        )
    db_session.flush()
    yield db_session


def test_only_the_words_about_the_risk_profile_are_removed(old_database: Session) -> None:
    before = _stored_prompts(old_database)

    _migrate(old_database, "upgrade", _REVISION)

    after = _stored_prompts(old_database)
    assert after.keys() == before.keys()
    for key, prompt in after.items():
        sentence, article = (
            (" Weight any crypto according to the portfolio's risk profile.", "a")
            if key[0] == "rebalance"
            else (" Weight the sleeve according to the portfolio's risk profile.", "the")
        )
        old = _words(before[key])
        assert old.count(sentence) == 1
        expected = old.replace(sentence, "").replace(
            f"for {article} {{risk_profile}} long-only", f"for {article} long-only"
        )
        assert _words(prompt) == expected, key
        assert re.search(r"risk[_\s]+profile", " ".join(prompt), re.IGNORECASE) is None, key


def test_downgrade_restores_the_exact_prompts_and_a_second_upgrade_works(
    old_database: Session,
) -> None:
    _migrate(old_database, "upgrade", _REVISION)
    upgraded = _stored_prompts(old_database)

    _migrate(old_database, "downgrade", _REVISION)
    assert _stored_prompts(old_database) == _seeded_prompts()

    _migrate(old_database, "upgrade", _REVISION)
    assert _stored_prompts(old_database) == upgraded


def test_portfolios_lose_only_their_risk_profile(old_database: Session) -> None:
    portfolio = add_portfolio(old_database)
    portfolio.rebalance_prompt_version = 6
    portfolio.session_metadata = {"risk_profile": "aggressive", "asset_types": "stocks"}
    without_metadata = add_portfolio(old_database)
    without_metadata.session_metadata = None
    with_json_null = add_portfolio(old_database)
    with_json_null.session_metadata = JSON.NULL
    old_database.flush()
    old_database.execute(text("UPDATE portfolios SET risk_profile = 'aggressive'"))

    _migrate(old_database, "upgrade", _REVISION)

    old_database.expire_all()
    assert portfolio.session_metadata == {"asset_types": "stocks"}
    assert (portfolio.rebalance_prompt_version, portfolio.crypto_rebalance_prompt_version) == (6, 1)
    assert without_metadata.session_metadata is None
    assert with_json_null.session_metadata is None

    _migrate(old_database, "downgrade", _REVISION)
    assert old_database.scalars(text("SELECT risk_profile FROM portfolios")).all() == [None] * 3


@pytest.mark.parametrize(
    "wording", ["Act as a {risk_profile} investor.", "Follow the Risk\n  profile."]
)
def test_unknown_wording_stops_the_upgrade_without_a_change(
    old_database: Session, wording: str
) -> None:
    add_portfolio(old_database).session_metadata = {"risk_profile": "aggressive"}
    old_database.add(RebalancePrompt(version=8, instructions=wording, input_template="Input"))
    old_database.flush()
    before = _stored_prompts(old_database)

    with pytest.raises(RuntimeError, match="rebalance version 8;"), old_database.begin_nested():
        _migrate(old_database, "upgrade", _REVISION)

    assert _stored_prompts(old_database) == before
    assert old_database.scalars(text("SELECT risk_profile FROM portfolios")).all() == [None]
    assert old_database.scalars(
        text("SELECT metadata ->> 'risk_profile' FROM paper_trading_sessions")
    ).all() == ["aggressive"]
