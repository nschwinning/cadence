"""Unit tests for the system-status probe service.

Probes are exercised without touching the network: stub/unconfigured branches
return early, and the configured branches are driven through monkeypatched seams
(injected provider, patched search function / OpenAI client factory). Each test
also guards the invariant that a probe never raises.
"""

from __future__ import annotations

import time

import pytest

from cadence.assets.market_data import AssetInfo
from cadence.config import settings
from cadence.credentials.constants import SearchProvider
from cadence.credentials.service import ApiKey, KeySet, WebSearchKey
from cadence.system import service

# --- Alpaca ------------------------------------------------------------------


def _search_keys(provider: str) -> KeySet:
    return KeySet(
        owner=None,
        web_search=WebSearchKey(provider=SearchProvider(provider), api_key="test-key"),
    )


def _openai_keys() -> KeySet:
    return KeySet(owner=None, openai=ApiKey(api_key="sk-test"))


def test_alpaca_stub_mode_makes_no_network_call(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ALPACA_STUB", True)

    # Any attempt to build a broker would be a bug in stub mode.
    def _boom() -> object:  # pragma: no cover - must never be called
        raise AssertionError("stub mode must not construct a broker")

    monkeypatch.setattr("cadence.broker.AlpacaBroker", _boom)

    result = service.probe_alpaca()

    assert result.configured is True
    assert result.identifier == "stub"
    assert result.reachable is None
    assert result.latency_ms is None


def test_alpaca_blank_creds_report_not_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ALPACA_STUB", False)
    monkeypatch.setattr(settings, "ALPACA_PAPER", True)

    result = service.probe_alpaca(KeySet(owner=None))

    assert result.configured is False
    assert result.identifier == "paper"
    assert result.reachable is None


# --- Web search --------------------------------------------------------------


def test_web_search_reachable_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "cadence.agents.tools._search_serpapi",
        lambda query, api_key: {"organic_results": [{"title": "ok"}]},
    )

    result = service.probe_web_search(_search_keys("serpapi"))

    assert result.configured is True
    assert result.identifier == "serpapi"
    assert result.reachable is True
    assert result.latency_ms is not None


def test_web_search_unreachable_on_error_payload(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "cadence.agents.tools._search_serper",
        lambda query, api_key: {"error": "Serper returned HTTP 500"},
    )

    result = service.probe_web_search(_search_keys("serper"))

    assert result.reachable is False
    assert result.detail == "error"


def test_web_search_unconfigured_is_not_probed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = service.probe_web_search(KeySet(owner=None))

    assert result.configured is False
    assert result.reachable is None


# --- yfinance ----------------------------------------------------------------


class _FakeProvider:
    """Minimal MarketDataProvider stand-in for the yfinance probe."""

    def __init__(self, *, raise_exc: Exception | None = None) -> None:
        self._raise = raise_exc

    def fetch_info(self, ticker: str) -> AssetInfo:
        if self._raise is not None:
            raise self._raise
        return AssetInfo(
            company_name="SPDR S&P 500 ETF Trust",
            exchange="ARCA",
            currency="USD",
            price=500.0,
            market_cap=None,
            quote_type="ETF",
        )


def test_yfinance_reachable_on_data() -> None:
    result = service.probe_yfinance(provider=_FakeProvider())

    assert result.configured is True
    assert result.identifier == "yfinance"
    assert result.reachable is True
    assert result.latency_ms is not None


def test_yfinance_unreachable_on_raise() -> None:
    result = service.probe_yfinance(
        provider=_FakeProvider(raise_exc=RuntimeError("boom"))
    )

    assert result.reachable is False
    assert result.detail is not None


# --- OpenAI ------------------------------------------------------------------


class _FakeModels:
    def __init__(self, *, raise_exc: Exception | None = None) -> None:
        self._raise = raise_exc

    def retrieve(self, model: str) -> object:
        if self._raise is not None:
            raise self._raise
        return object()


class _FakeOpenAIClient:
    def __init__(self, *, raise_exc: Exception | None = None) -> None:
        self.models = _FakeModels(raise_exc=raise_exc)


def test_openai_reachable_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service, "_build_openai_client", lambda api_key: _FakeOpenAIClient())

    result = service.probe_openai(_openai_keys())

    assert result.configured is True
    assert result.identifier == settings.AI_PORTFOLIO_MODEL
    assert result.reachable is True
    assert result.latency_ms is not None


def test_openai_unreachable_with_auth_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    class AuthenticationError(Exception):
        pass

    monkeypatch.setattr(
        service,
        "_build_openai_client",
        lambda api_key: _FakeOpenAIClient(raise_exc=AuthenticationError("invalid api key")),
    )

    result = service.probe_openai(_openai_keys())

    assert result.reachable is False
    assert result.detail == "unauthorized"


def test_openai_unconfigured_is_not_probed(monkeypatch: pytest.MonkeyPatch) -> None:
    result = service.probe_openai(KeySet(owner=None))

    assert result.configured is False
    assert result.reachable is None


# --- Model gateway (LiteLLM) -------------------------------------------------


def test_litellm_unconfigured_is_not_probed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LITELLM_BASE_URL", "")

    result = service.probe_litellm()

    assert result.configured is False
    assert result.reachable is None


def test_litellm_reachable_on_success(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LITELLM_BASE_URL", "http://litellm:4000")
    monkeypatch.setattr(service, "_check_litellm_liveness", lambda base_url: None)

    result = service.probe_litellm()

    assert result.configured is True
    assert result.identifier == "http://litellm:4000"
    assert result.reachable is True
    assert result.latency_ms is not None


def test_litellm_unreachable_with_detail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "LITELLM_BASE_URL", "http://litellm:4000")

    def _boom(base_url: str) -> None:
        raise ConnectionError("connection refused")

    monkeypatch.setattr(service, "_check_litellm_liveness", _boom)

    result = service.probe_litellm()

    assert result.configured is True
    assert result.reachable is False
    assert result.detail is not None


# --- Aggregator --------------------------------------------------------------


def test_get_system_status_bounds_a_slow_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "SYSTEM_STATUS_PROBE_TIMEOUT_SECONDS", 0.2)

    def _slow() -> service.ProbeResult:
        time.sleep(5)  # well past the timeout
        return service.ProbeResult(name="Alpaca", configured=True, reachable=True)

    def _fast() -> service.ProbeResult:
        return service.ProbeResult(
            name="yfinance", configured=True, reachable=True, latency_ms=1.0
        )

    monkeypatch.setattr(
        service, "_probes", lambda keys, platform: [("Alpaca", _slow), ("yfinance", _fast)]
    )

    start = time.perf_counter()
    status = service.get_system_status()
    elapsed = time.perf_counter() - start

    # Bounded by roughly the single timeout, not the 5s sleep.
    assert elapsed < 2.0

    by_name = {b.name: b for b in status.backends}
    assert set(by_name) == {"Alpaca", "yfinance"}
    assert by_name["Alpaca"].reachable is False
    assert by_name["Alpaca"].detail == "timeout"
    assert by_name["yfinance"].reachable is True


def test_get_system_status_isolates_a_raising_probe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _raises() -> service.ProbeResult:
        raise RuntimeError("kaboom")

    def _ok() -> service.ProbeResult:
        return service.ProbeResult(name="yfinance", configured=True, reachable=True)

    monkeypatch.setattr(
        service, "_probes", lambda keys, platform: [("Alpaca", _raises), ("yfinance", _ok)]
    )

    status = service.get_system_status()

    by_name = {b.name: b for b in status.backends}
    assert by_name["Alpaca"].reachable is False
    assert by_name["yfinance"].reachable is True


# --- Key sets: the caller's, plus the platform's for admins -------------------------


def test_status_probes_with_the_callers_keys_and_platform_for_admins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[tuple[str, str | None]] = []

    def _fake_openai(api_key: str) -> object:
        seen.append(("openai", api_key))
        return _FakeOpenAIClient()

    monkeypatch.setattr(service, "_build_openai_client", _fake_openai)
    monkeypatch.setattr(service, "probe_yfinance", lambda: service.ProbeResult("yfinance", True))
    monkeypatch.setattr(service, "probe_litellm", lambda: service.ProbeResult("Model gateway", False))
    user = KeySet(owner=None, openai=ApiKey(api_key="sk-user"))
    platform = KeySet(owner=None, openai=ApiKey(api_key="sk-platform"))

    status = service.get_system_status(user, platform)

    names = [b.name for b in status.backends]
    assert "Platform · OpenAI" in names and "Platform · Alpaca" in names
    assert sorted(key for _, key in seen) == ["sk-platform", "sk-user"]
    plain = service.get_system_status(user)
    assert not any(b.name.startswith("Platform") for b in plain.backends)
