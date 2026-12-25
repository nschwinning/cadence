"""Tests for stored provider keys: encryption, key sets, verification and the change block."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
import requests
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session
from tests.fakes import FakeClients

from cadence.accounts.models import LEGACY_OWNER_ID, User
from cadence.api.app import app
from cadence.assets.models import Asset
from cadence.bot_orchestrator import service as orchestrator_service
from cadence.broker.alpaca import LIVE_BASE_URL, PAPER_BASE_URL, AlpacaBroker
from cadence.broker.stub import StubBroker
from cadence.config import settings
from cadence.credentials import crypto, service
from cadence.credentials.constants import (
    PROVIDER_LABELS,
    Provider,
    SearchProvider,
    VerifyStatus,
)
from cadence.credentials.crypto import SecretsKeyError
from cadence.credentials.errors import (
    InvalidKeyPayloadError,
    KeyChangeBlockedError,
    KeyRejectedError,
    MissingKeysError,
)
from cadence.credentials.models import CredentialEntry
from cadence.credentials.resolver import KeyResolver
from cadence.credentials.verify import ProviderVerifier
from cadence.notify.null import NullNotifier
from cadence.paper_trading.models import PaperTradingSession, SessionPosition
from cadence.portfolios import service as portfolios_service
from cadence.strategy_bots import service as bot_service

_KEY_A = Fernet.generate_key().decode()
_KEY_B = Fernet.generate_key().decode()


@pytest.fixture(autouse=True)
def _secrets_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "CADENCE_SECRETS_KEY", _KEY_A)


# Encryption ----------------------------------------------------------------------
def test_round_trip_hides_the_secret() -> None:
    token = crypto.encrypt({"api_key": "sk-secret-1234"})
    assert b"sk-secret" not in token
    assert crypto.decrypt(token) == {"api_key": "sk-secret-1234"}


def test_rotation_reads_old_and_writes_new(monkeypatch: pytest.MonkeyPatch) -> None:
    old = crypto.encrypt({"api_key": "old"})
    monkeypatch.setattr(settings, "CADENCE_SECRETS_KEY", f"{_KEY_B},{_KEY_A}")
    assert crypto.decrypt(old) == {"api_key": "old"}
    new = crypto.encrypt({"api_key": "new"})
    monkeypatch.setattr(settings, "CADENCE_SECRETS_KEY", _KEY_B)
    assert crypto.decrypt(new) == {"api_key": "new"}


def test_wrong_key_names_the_setting_not_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    token = crypto.encrypt({"api_key": "sk-secret-1234"})
    monkeypatch.setattr(settings, "CADENCE_SECRETS_KEY", _KEY_B)
    with pytest.raises(SecretsKeyError, match="CADENCE_SECRETS_KEY") as info:
        crypto.decrypt(token)
    assert "sk-secret" not in str(info.value)


@pytest.mark.parametrize("raw", ["", "  ", "not-a-fernet-key"])
def test_missing_or_malformed_key(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setattr(settings, "CADENCE_SECRETS_KEY", raw)
    with pytest.raises(SecretsKeyError, match="CADENCE_SECRETS_KEY"):
        crypto.encrypt({"api_key": "x"})


def test_startup_check(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    crypto.check_secrets_key(db_session)  # nothing stored: fine even without a key
    db_session.add(
        CredentialEntry(
            owner_user_id=None,
            provider="openai",
            ciphertext=crypto.encrypt({"api_key": "sk-1"}),
            hint="sk-1",
            verify_status="verified",
        )
    )
    db_session.flush()
    crypto.check_secrets_key(db_session)

    monkeypatch.setattr(settings, "CADENCE_SECRETS_KEY", _KEY_B)
    with pytest.raises(SecretsKeyError):
        crypto.check_secrets_key(db_session)
    monkeypatch.setattr(settings, "CADENCE_SECRETS_KEY", "")
    with pytest.raises(SecretsKeyError, match="not set"):
        crypto.check_secrets_key(db_session)


# Key sets --------------------------------------------------------------------------
class _AcceptAll:
    """A verifier that accepts every key and records what it saw."""

    def __init__(self) -> None:
        self.seen: list[Provider] = []

    def __call__(self, provider: Provider, payload: dict[str, Any]) -> VerifyStatus:
        self.seen.append(provider)
        return VerifyStatus.UNVERIFIED if provider is Provider.WEB_SEARCH else VerifyStatus.VERIFIED


def _user(db: Session, name: str = "alice") -> uuid.UUID:
    user = User(keycloak_sub=f"sub-{name}-{uuid.uuid4()}", username=name)
    db.add(user)
    db.flush()
    return user.id


def test_masked_view_never_contains_secrets(db_session: Session) -> None:
    owner = _user(db_session)
    view = service.save_entry(
        db_session, owner, Provider.OPENAI, {"api_key": "sk-secret-ABCD"}, verifier=_AcceptAll()
    )
    assert (view.is_set, view.hint, view.verify_status) == (True, "ABCD", "verified")
    views = service.masked_entries(db_session, owner)
    assert [v.provider for v in views] == list(Provider)
    assert "sk-secret" not in repr(views)
    stored = db_session.execute(select(CredentialEntry.ciphertext)).scalar_one()
    assert b"sk-secret" not in stored


def test_key_set_decrypts_and_hides_secrets_in_repr(db_session: Session) -> None:
    owner = _user(db_session)
    verifier = _AcceptAll()
    service.save_entry(
        db_session,
        owner,
        Provider.WEB_SEARCH,
        {"api_key": "serper-secret-1", "search_provider": "serper"},
        verifier=verifier,
    )
    service.save_entry(
        db_session,
        owner,
        Provider.PUSHOVER,
        {"user": "u-secret", "token": "t-secret"},
        verifier=verifier,
    )
    keys = service.key_set(db_session, owner)
    assert keys.web_search == service.WebSearchKey(SearchProvider.SERPER, "serper-secret-1")
    assert keys.pushover is not None and keys.pushover.token == "t-secret"
    assert keys.openai is None
    assert "secret" not in repr(keys)
    assert service.masked_entries(db_session, owner)[3].verify_status == "unverified"


def test_platform_set_is_separate(db_session: Session) -> None:
    owner = _user(db_session)
    service.save_entry(
        db_session,
        service.PLATFORM,
        Provider.OPENAI,
        {"api_key": "sk-platform"},
        verifier=_AcceptAll(),
    )
    assert service.key_set(db_session, owner).openai is None
    platform = service.key_set(db_session, service.PLATFORM)
    assert platform.openai is not None and platform.is_platform and platform.account == "platform"


def test_replace_and_remove(db_session: Session) -> None:
    owner = _user(db_session)
    for key in ("sk-first-1111", "sk-second-2222"):
        service.save_entry(
            db_session, owner, Provider.OPENAI, {"api_key": key}, verifier=_AcceptAll()
        )
    keys = service.key_set(db_session, owner)
    assert keys.openai is not None and keys.openai.api_key == "sk-second-2222"
    service.remove_entry(db_session, owner, Provider.OPENAI)
    assert service.key_set(db_session, owner).openai is None


def test_require_names_every_missing_provider(db_session: Session) -> None:
    keys = service.key_set(db_session, _user(db_session))
    with pytest.raises(MissingKeysError) as info:
        keys.require(Provider.ALPACA, Provider.OPENAI)
    assert info.value.providers == [Provider.ALPACA, Provider.OPENAI]
    assert "Alpaca" in str(info.value) and "OpenAI" in str(info.value)


def test_mocked_brokerage_needs_no_alpaca_keys(
    db_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ALPACA_STUB", True)
    owner = _user(db_session)
    service.key_set(db_session, owner).require(Provider.ALPACA)
    with pytest.raises(KeyRejectedError, match="mocked brokerage"):
        service.save_entry(
            db_session,
            owner,
            Provider.ALPACA,
            {"key_id": "k", "secret": "s"},
            verifier=_AcceptAll(),
        )


@pytest.mark.parametrize(
    ("provider", "payload"),
    [
        (Provider.ALPACA, {"key_id": "k"}),
        (Provider.OPENAI, {"api_key": "  "}),
        (Provider.WEB_SEARCH, {"api_key": "x", "search_provider": "google"}),
    ],
)
def test_invalid_payloads(db_session: Session, provider: Provider, payload: dict[str, Any]) -> None:
    with pytest.raises(InvalidKeyPayloadError):
        service.save_entry(db_session, _user(db_session), provider, payload, verifier=_AcceptAll())


# Verification ----------------------------------------------------------------------
class _Response:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        self.text = "{}"

    def json(self) -> dict[str, Any]:
        return {}


class _Http:
    """Answers by URL prefix; records the calls."""

    def __init__(self, answers: dict[str, int | Exception]) -> None:
        self._answers = answers
        self.calls: list[str] = []

    def _answer(self, url: str) -> _Response:
        self.calls.append(url)
        answer = next(a for prefix, a in self._answers.items() if url.startswith(prefix))
        if isinstance(answer, Exception):
            raise answer
        return _Response(answer)

    def get(self, url: str, **_: Any) -> _Response:
        return self._answer(url)

    def post(self, url: str, **_: Any) -> _Response:
        return self._answer(url)

    def request(self, method: str, url: str, **_: Any) -> _Response:
        return self._answer(url)


@pytest.mark.parametrize(
    ("provider", "payload", "url"),
    [
        (Provider.OPENAI, {"api_key": "k"}, "https://api.openai.com"),
        (Provider.ANTHROPIC, {"api_key": "k"}, "https://api.anthropic.com"),
        (Provider.PUSHOVER, {"user": "u", "token": "t"}, "https://api.pushover.net"),
    ],
)
def test_verifier_accepts_and_rejects(
    provider: Provider, payload: dict[str, Any], url: str
) -> None:
    assert ProviderVerifier(_Http({url: 200}))(provider, payload) is VerifyStatus.VERIFIED
    rejected = 400 if provider is Provider.PUSHOVER else 401
    with pytest.raises(KeyRejectedError, match=PROVIDER_LABELS[provider]):
        ProviderVerifier(_Http({url: rejected}))(provider, payload)
    with pytest.raises(KeyRejectedError, match="could not be reached"):
        ProviderVerifier(_Http({url: requests.exceptions.ConnectionError("down")}))(
            provider, payload
        )


def test_web_search_is_not_checked() -> None:
    http = _Http({})
    status = ProviderVerifier(http)(Provider.WEB_SEARCH, {"api_key": "k"})
    assert status is VerifyStatus.UNVERIFIED and http.calls == []


def test_alpaca_must_match_the_configured_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ALPACA_PAPER", True)
    payload = {"key_id": "k", "secret": "s"}
    ok = _Http({PAPER_BASE_URL: 200})
    assert ProviderVerifier(ok)(Provider.ALPACA, payload) is VerifyStatus.VERIFIED
    live = _Http({PAPER_BASE_URL: 401, LIVE_BASE_URL: 200})
    with pytest.raises(KeyRejectedError, match="live account"):
        ProviderVerifier(live)(Provider.ALPACA, payload)
    bad = _Http({PAPER_BASE_URL: 401, LIVE_BASE_URL: 401})
    with pytest.raises(KeyRejectedError, match="rejected"):
        ProviderVerifier(bad)(Provider.ALPACA, payload)


def test_rejected_key_keeps_the_previous_one(db_session: Session) -> None:
    owner = _user(db_session)
    service.save_entry(
        db_session, owner, Provider.ANTHROPIC, {"api_key": "sk-ant-good"}, verifier=_AcceptAll()
    )

    def _reject(provider: Provider, payload: dict[str, Any]) -> VerifyStatus:
        raise KeyRejectedError("Anthropic rejected the key")

    with pytest.raises(KeyRejectedError):
        service.save_entry(
            db_session, owner, Provider.ANTHROPIC, {"api_key": "sk-ant-bad"}, verifier=_reject
        )
    keys = service.key_set(db_session, owner)
    assert keys.anthropic is not None and keys.anthropic.api_key == "sk-ant-good"


# Alpaca change block ----------------------------------------------------------------
@pytest.fixture
def _aapl(db_session: Session) -> None:
    db_session.add(
        Asset(
            ticker="AAPL",
            name="Apple",
            sector="technology",
            category="stock",
            currency="USD",
            is_eligible=True,
            criteria_results=[],
        )
    )
    db_session.flush()


def _alpaca(db: Session, owner: uuid.UUID) -> None:
    service.save_entry(
        db, owner, Provider.ALPACA, {"key_id": "PK1234", "secret": "s"}, verifier=_AcceptAll()
    )


@pytest.mark.usefixtures("_aapl")
def test_alpaca_change_blocked_by_an_active_bot(db_session: Session) -> None:
    owner = _user(db_session)
    _alpaca(db_session, owner)
    bot_service.create_bot_session(
        db_session,
        strategy_key="ma_crossover",
        tickers=["AAPL"],
        initial_capital=1_000.0,
        benchmark="SP500",
        strategy_params={"fast_period": 2, "slow_period": 3},
        owner_user_id=owner,
    )
    with pytest.raises(KeyChangeBlockedError, match="an active bot"):
        _alpaca(db_session, owner)
    with pytest.raises(KeyChangeBlockedError):
        service.remove_entry(db_session, owner, Provider.ALPACA)
    # Other providers may change at any time.
    service.save_entry(
        db_session, owner, Provider.OPENAI, {"api_key": "sk-new"}, verifier=_AcceptAll()
    )


def test_alpaca_change_blocked_by_open_positions_and_orchestrators(db_session: Session) -> None:
    owner = _user(db_session)
    _alpaca(db_session, owner)
    portfolio = portfolios_service.create_portfolio(
        db_session, name="P", stocks=["AAPL"], owner_user_id=owner
    )
    session = PaperTradingSession(
        portfolio_id=portfolio.id,
        strategy_key="ai_buy_hold",
        rebalance_prompt_version=1,
        crypto_rebalance_prompt_version=1,
        model="gpt-5-mini",
        status="stopped",
    )
    db_session.add(session)
    db_session.flush()
    db_session.add(SessionPosition(session_id=session.id, ticker="AAPL", quantity=1, avg_cost=1))
    orchestrator_service.create_orchestrator(
        db_session, label="O", capital=10_000.0, owner_user_id=owner
    )
    db_session.flush()
    assert service.open_trading(db_session, owner) == [
        "a portfolio with open positions",
        "an active orchestrator",
    ]


@pytest.mark.usefixtures("_aapl")
def test_alpaca_change_allowed_when_nothing_is_open(db_session: Session) -> None:
    owner = _user(db_session)
    other = _user(db_session, "bob")
    _alpaca(db_session, owner)
    bot_service.create_bot_session(  # someone else's bot does not block
        db_session,
        strategy_key="ma_crossover",
        tickers=["AAPL"],
        initial_capital=1_000.0,
        benchmark="SP500",
        strategy_params={"fast_period": 2, "slow_period": 3},
        owner_user_id=other,
    )
    _alpaca(db_session, owner)
    service.remove_entry(db_session, owner, Provider.ALPACA)


# Resolver ---------------------------------------------------------------------------
def test_resolver_builds_clients_from_stored_keys(db_session: Session) -> None:
    owner = _user(db_session)
    service.save_entry(
        db_session,
        owner,
        Provider.ALPACA,
        {"key_id": "PKALICE", "secret": "s1"},
        verifier=_AcceptAll(),
    )
    resolver = KeyResolver(db_session)
    broker = resolver.broker(owner)
    assert isinstance(broker, AlpacaBroker)
    assert broker._headers["APCA-API-KEY-ID"] == "PKALICE"
    assert isinstance(resolver.notifier(owner), NullNotifier)
    with pytest.raises(MissingKeysError):
        resolver.broker(_user(db_session, "bob"))
    with pytest.raises(MissingKeysError) as info:
        resolver.market_data(service.PLATFORM)
    assert info.value.platform


def test_fake_clients_resolve_per_owner(fake_clients: FakeClients, db_session: Session) -> None:
    alice, bob = uuid.uuid4(), uuid.uuid4()
    fake_clients.brokers[alice] = StubBroker()
    fake_clients.brokers[bob] = StubBroker()
    resolver = fake_clients.resolver(db_session)
    assert resolver.broker(alice) is fake_clients.brokers[alice]
    assert resolver.broker(bob) is fake_clients.brokers[bob]
    assert fake_clients.broker_calls == [alice, bob]


# HTTP mapping -----------------------------------------------------------------------
def _handle(exc: Exception) -> tuple[int, dict[str, Any]]:
    import asyncio
    import json

    handler = app.exception_handlers[type(exc)]
    response = asyncio.run(handler(None, exc))  # type: ignore[arg-type]
    return response.status_code, json.loads(response.body)


def test_missing_keys_maps_to_409() -> None:
    status_code, body = _handle(MissingKeysError([Provider.OPENAI, Provider.ALPACA]))
    assert status_code == 409
    assert body["code"] == "missing_keys"
    assert body["missing"] == ["alpaca", "openai"]
    assert body["platform"] is False
    assert "Add your keys in Settings" in body["detail"]


def test_missing_platform_keys_point_to_the_admin_page() -> None:
    status_code, body = _handle(MissingKeysError([Provider.OPENAI], platform=True))
    assert status_code == 409 and body["platform"] is True
    assert "Admin page" in body["detail"]


def test_key_errors_map_to_their_status() -> None:
    assert _handle(KeyChangeBlockedError("open"))[0] == 409
    assert _handle(KeyRejectedError("OpenAI rejected the key"))[0] == 422
    assert _handle(InvalidKeyPayloadError("api_key is required"))[0] == 422


def test_missing_keys_on_a_route(
    client: TestClient, fake_clients: FakeClients
) -> None:
    fake_clients.keys[LEGACY_OWNER_ID] = service.KeySet(owner=LEGACY_OWNER_ID)
    resp = client.post("/api/v1/account/reconcile-orders")
    assert resp.status_code == 409
    assert resp.json()["missing"] == ["alpaca"]


def test_short_keys_get_no_revealing_hint(db_session: Session) -> None:
    owner = _user(db_session)
    view = service.save_entry(
        db_session, owner, Provider.PUSHOVER, {"user": "u12", "token": "t"}, verifier=_AcceptAll()
    )
    assert view.hint == "····"
