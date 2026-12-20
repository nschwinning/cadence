"""Tests for the process-wide logging setup, request context and background-job logging."""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import Depends, FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError
from tests.test_auth import _bearer, _token, auth_on  # noqa: F401 - fixture import

from cadence import auth
from cadence.agents.gateway import log_agent_run
from cadence.api.app import app as cadence_app
from cadence.config import Settings, settings
from cadence.database import hide_statement_parameters
from cadence.logging_config import (
    ContextFilter,
    HealthCheckFilter,
    JsonFormatter,
    RequestContext,
    RequestContextMiddleware,
    TextFormatter,
    _request_ctx,
    configure_logging,
    current_request_context,
    submit_logged,
)

_LOGGER = "cadence.test_logging"
_RESTORED = ("uvicorn", "uvicorn.error", "uvicorn.access")


@pytest.fixture
def restore_logging() -> Iterator[None]:
    """Undo :func:`configure_logging` so later tests keep pytest's capture handlers."""
    root = logging.getLogger()
    saved_root = (root.handlers[:], root.level)
    saved = {
        name: (lg.handlers[:], lg.level, lg.propagate, lg.filters[:])
        for name in _RESTORED
        for lg in [logging.getLogger(name)]
    }
    yield
    root.handlers[:] = saved_root[0]
    root.setLevel(saved_root[1])
    for name, (handlers, level, propagate, filters) in saved.items():
        lg = logging.getLogger(name)
        lg.handlers[:] = handlers
        lg.setLevel(level)
        lg.propagate = propagate
        lg.filters[:] = filters


@pytest.fixture
def context_caplog(caplog: pytest.LogCaptureFixture) -> Iterator[pytest.LogCaptureFixture]:
    """caplog whose records carry the request id and user, as the real handler's do."""
    context_filter = ContextFilter()
    caplog.handler.addFilter(context_filter)
    caplog.set_level(logging.INFO)
    yield caplog
    caplog.handler.removeFilter(context_filter)


def _configured(**overrides: object) -> Settings:
    return settings.model_copy(update=overrides)


def _record(msg: str, *args: object, exc_info: object = None) -> logging.LogRecord:
    return logging.LogRecord(_LOGGER, logging.ERROR, __file__, 1, msg, args, exc_info)  # type: ignore[arg-type]


# Settings ------------------------------------------------------------------------------


def test_log_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("LOG_FORMAT", "json")
    loaded = Settings()
    assert loaded.LOG_LEVEL == "DEBUG"
    assert loaded.LOG_FORMAT == "json"


def test_log_settings_default_to_info_text() -> None:
    fields = Settings.model_fields
    assert fields["LOG_LEVEL"].default == "INFO"
    assert fields["LOG_FORMAT"].default == "text"


@pytest.mark.parametrize("override", [{"LOG_LEVEL": "verbose"}, {"LOG_FORMAT": "xml"}])
def test_unknown_log_level_or_format_is_rejected(override: dict[str, str]) -> None:
    with pytest.raises(ValidationError):
        Settings(**override)  # type: ignore[arg-type]


# configure_logging ---------------------------------------------------------------------


def test_application_info_lines_reach_stdout(
    restore_logging: None, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(_configured(LOG_LEVEL="INFO", LOG_FORMAT="text"))
    logging.getLogger("cadence.example").info("tick done")

    out = capsys.readouterr().out
    assert "INFO cadence.example: tick done" in out


def test_warning_level_suppresses_info(
    restore_logging: None, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(_configured(LOG_LEVEL="WARNING", LOG_FORMAT="text"))
    logging.getLogger("cadence.example").info("quiet")
    logging.getLogger("cadence.example").warning("loud")

    out = capsys.readouterr().out
    assert "quiet" not in out
    assert "WARNING cadence.example: loud" in out


def test_json_format_writes_one_object_per_line(
    restore_logging: None, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(_configured(LOG_LEVEL="INFO", LOG_FORMAT="json"))
    log = logging.getLogger("cadence.example")
    log.info("first")
    try:
        raise RuntimeError("boom")
    except RuntimeError:
        log.exception("second")

    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 2
    first, second = (json.loads(line) for line in lines)
    assert first["level"] == "INFO" and first["message"] == "first"
    assert first["logger"] == "cadence.example"
    assert first["request_id"] == "" and first["user"] == ""
    assert second["level"] == "ERROR"
    assert "RuntimeError: boom" in second["exc"]


def test_health_checks_are_dropped_from_the_access_log(
    restore_logging: None, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging(_configured(LOG_LEVEL="INFO", LOG_FORMAT="text"))
    access = logging.getLogger("uvicorn.access")
    line = '%s - "%s %s HTTP/%s" %d'
    access.info(line, "10.0.0.1", "GET", "/health", "1.1", 200)
    access.info(line, "10.0.0.1", "GET", "/health?probe=1", "1.1", 200)
    access.info(line, "10.0.0.1", "GET", "/api/v1/portfolios", "1.1", 200)

    out = capsys.readouterr().out
    assert "/health" not in out
    assert "/api/v1/portfolios" in out


def test_health_filter_keeps_records_without_access_args() -> None:
    assert HealthCheckFilter().filter(_record("server started"))


def test_text_format_includes_request_context() -> None:
    record = _record("hello")
    record.request_id = "abc123"
    record.user = "user-1"
    assert TextFormatter().format(record).endswith("ERROR cadence.test_logging [abc123 user-1]: hello")

    bare = _record("hello")
    bare.request_id = ""
    bare.user = ""
    assert TextFormatter().format(bare).endswith("ERROR cadence.test_logging: hello")


def test_json_formatter_keeps_traceback_in_the_object() -> None:
    try:
        raise ValueError("bad")
    except ValueError:
        record = _record("failed %s", "x", exc_info=sys.exc_info())
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "failed x"
    assert payload["exc"].startswith("Traceback")


# Request context middleware ----------------------------------------------------------


def _context_app(*, with_auth: bool = False) -> FastAPI:
    deps = [Depends(auth.authorize)] if with_auth else []
    mini = FastAPI(dependencies=deps)
    mini.add_middleware(RequestContextMiddleware)

    @mini.get("/ping")
    def ping() -> dict[str, str]:
        logging.getLogger(_LOGGER).info("pinged")
        ctx = current_request_context()
        assert ctx is not None
        return {"request_id": ctx.request_id, "user": ctx.user}

    return mini


def _pinged(caplog: pytest.LogCaptureFixture) -> logging.LogRecord:
    [record] = [r for r in caplog.records if r.getMessage() == "pinged"]
    return record


def test_valid_caller_request_id_is_echoed_and_logged(
    context_caplog: pytest.LogCaptureFixture,
) -> None:
    resp = TestClient(_context_app()).get("/ping", headers={"X-Request-ID": "abc123"})

    assert resp.headers["X-Request-ID"] == "abc123"
    assert resp.json()["request_id"] == "abc123"
    assert _pinged(context_caplog).request_id == "abc123"  # type: ignore[attr-defined]


def test_invalid_caller_request_id_is_replaced(context_caplog: pytest.LogCaptureFixture) -> None:
    resp = TestClient(_context_app()).get("/ping", headers={"X-Request-ID": "bad id\n<script>"})

    generated = resp.headers["X-Request-ID"]
    assert generated != "bad id\n<script>"
    assert len(generated) == 16
    assert _pinged(context_caplog).request_id == generated  # type: ignore[attr-defined]


def test_missing_request_id_is_generated(context_caplog: pytest.LogCaptureFixture) -> None:
    resp = TestClient(_context_app()).get("/ping")
    assert resp.headers["X-Request-ID"] == resp.json()["request_id"]


def test_records_outside_a_request_have_empty_context(
    context_caplog: pytest.LogCaptureFixture,
) -> None:
    assert current_request_context() is None
    logging.getLogger(_LOGGER).info("background")

    [record] = context_caplog.records
    assert record.request_id == ""  # type: ignore[attr-defined]
    assert record.user == ""  # type: ignore[attr-defined]


def test_authenticated_request_carries_the_user_subject(
    auth_on: None,  # noqa: F811 - fixture
    context_caplog: pytest.LogCaptureFixture,
) -> None:
    token = _token(auth.VIEWER, sub="sub-42", username="someone@example.com")
    resp = TestClient(_context_app(with_auth=True)).get("/ping", headers=_bearer(token))

    assert resp.status_code == 200
    assert resp.json()["user"] == "sub-42"
    record = _pinged(context_caplog)
    assert record.user == "sub-42"  # type: ignore[attr-defined]


# Background jobs ---------------------------------------------------------------------


def test_background_job_keeps_the_request_id(context_caplog: pytest.LogCaptureFixture) -> None:
    def job() -> str:
        logging.getLogger(_LOGGER).info("working")
        return "done"

    token = _request_ctx.set(RequestContext(request_id="req-7", user="user-1"))
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = submit_logged(pool, logging.getLogger(_LOGGER), "job", job)
            assert future.result() == "done"
    finally:
        _request_ctx.reset(token)

    [record] = [r for r in context_caplog.records if r.getMessage() == "working"]
    assert record.request_id == "req-7"  # type: ignore[attr-defined]
    assert record.user == "user-1"  # type: ignore[attr-defined]


def test_background_job_crash_is_logged_with_traceback(
    context_caplog: pytest.LogCaptureFixture,
) -> None:
    def job(run_id: int) -> None:
        raise RuntimeError(f"run {run_id} exploded")

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = submit_logged(pool, logging.getLogger(_LOGGER), "build run 5", job, 5)
        assert isinstance(future.exception(), RuntimeError)

    [record] = [r for r in context_caplog.records if r.levelno == logging.ERROR]
    assert record.getMessage() == "background job failed: build run 5"
    assert record.exc_info is not None


# LLM runs ----------------------------------------------------------------------------


def _agent_line(caplog: pytest.LogCaptureFixture) -> str:
    [record] = [r for r in caplog.records if r.getMessage().startswith("agent run:")]
    assert record.levelno == logging.INFO
    return record.getMessage()


def test_agent_run_logs_success(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="cadence.agents")
    with log_agent_run("recommender", "claude-sonnet-5-5"):
        pass

    line = _agent_line(caplog)
    assert "agent=recommender model=claude-sonnet-5-5" in line
    assert line.endswith("outcome=succeeded")
    assert "duration=" in line


def test_agent_run_logs_failure(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="cadence.agents")
    with pytest.raises(RuntimeError), log_agent_run("summary", "m"):
        raise RuntimeError("model error")

    assert _agent_line(caplog).endswith("outcome=failed")


def test_agent_run_logs_timeout(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="cadence.agents")
    with pytest.raises(TimeoutError), log_agent_run("orchestrator", "m"):
        raise TimeoutError

    assert _agent_line(caplog).endswith("outcome=timed out")


# Database and broker-unavailable handler ---------------------------------------------


@pytest.mark.parametrize(
    ("environment", "hidden"),
    [("DEV", False), (" dev ", False), ("QA", True), ("PRD", True)],
)
def test_statement_parameters_hidden_outside_dev(environment: str, hidden: bool) -> None:
    assert hide_statement_parameters(environment) is hidden


def test_broker_unavailable_answer_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    handler = cadence_app.exception_handlers[ConnectionError]
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/v1/assets",
            "headers": [],
            "query_string": b"",
            "server": ("testserver", 80),
            "scheme": "http",
            "root_path": "",
        }
    )

    with caplog.at_level(logging.WARNING, logger="cadence.api"):
        response = asyncio.run(handler(request, ConnectionError("Alpaca unreachable")))

    assert response.status_code == 503
    [record] = [r for r in caplog.records if r.name.startswith("cadence.api")]
    assert record.levelno == logging.WARNING
    assert record.getMessage() == (
        "broker unavailable: POST /api/v1/assets answered 503: Alpaca unreachable"
    )
