"""Process-wide logging: one stdout handler, text or JSON, with request context.

Uvicorn configures only its own loggers, so without this the application's INFO lines
are dropped and its warnings print without time or level. :func:`configure_logging`
replaces that setup once the app is imported, routing the server's lines through the
same handler and format.
"""

from __future__ import annotations

import contextvars
import json
import logging
import logging.config
import re
import uuid
from collections.abc import Awaitable, Callable, MutableMapping
from concurrent.futures import Future
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from cadence.config import Settings

HEALTH_PATH = "/health"
REQUEST_ID_HEADER = "X-Request-ID"
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


@dataclass
class RequestContext:
    """Per-request values copied onto log records.

    Mutable on purpose: sync dependencies run in a thread pool on a *copy* of the
    context, so they cannot set a new value that the endpoint would see, but they can
    update the object the copy still points at.
    """

    request_id: str
    user: str = ""


_request_ctx: ContextVar[RequestContext | None] = ContextVar("cadence_request_ctx", default=None)


def current_request_context() -> RequestContext | None:
    return _request_ctx.get()


def set_request_user(subject: str) -> None:
    """Attach the authenticated user's identity-provider subject to the current request."""
    ctx = _request_ctx.get()
    if ctx is not None:
        ctx.user = subject


class ContextFilter(logging.Filter):
    """Copy the request id and user subject (empty outside a request) onto each record."""

    def filter(self, record: logging.LogRecord) -> bool:
        ctx = _request_ctx.get()
        record.request_id = ctx.request_id if ctx else ""
        record.user = ctx.user if ctx else ""
        return True


class HealthCheckFilter(logging.Filter):
    """Drop uvicorn access-log records for the health endpoint."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            return args[2].split("?", 1)[0] != HEALTH_PATH
        return True


class TextFormatter(logging.Formatter):
    """``time LEVEL logger [request user]: message``; the bracket is omitted outside a request."""

    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s%(ctx)s: %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        parts = [p for p in (getattr(record, "request_id", ""), getattr(record, "user", "")) if p]
        record.ctx = f" [{' '.join(parts)}]" if parts else ""
        return super().format(record)


class JsonFormatter(logging.Formatter):
    """One JSON object per line; a traceback stays inside the same object."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, tz=UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", ""),
            "user": getattr(record, "user", ""),
        }
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        if record.stack_info:
            payload["stack"] = self.formatStack(record.stack_info)
        return json.dumps(payload, default=str)


def configure_logging(settings: Settings) -> None:
    """Install the stdout handler on the root and uvicorn loggers."""
    formatter = "json" if settings.LOG_FORMAT == "json" else "text"
    logging.config.dictConfig(
        {
            "version": 1,
            "disable_existing_loggers": False,
            "filters": {
                "context": {"()": ContextFilter},
                "health": {"()": HealthCheckFilter},
            },
            "formatters": {
                "text": {"()": TextFormatter},
                "json": {"()": JsonFormatter},
            },
            "handlers": {
                "stdout": {
                    "class": "logging.StreamHandler",
                    "stream": "ext://sys.stdout",
                    "formatter": formatter,
                    "filters": ["context"],
                },
                "access": {
                    "class": "logging.StreamHandler",
                    "stream": "ext://sys.stdout",
                    "formatter": formatter,
                    "filters": ["context", "health"],
                },
            },
            "root": {"level": settings.LOG_LEVEL, "handlers": ["stdout"]},
            "loggers": {
                "uvicorn": {"level": "INFO", "handlers": ["stdout"], "propagate": False},
                "uvicorn.error": {"level": "INFO", "handlers": [], "propagate": True},
                "uvicorn.access": {"level": "INFO", "handlers": ["access"], "propagate": False},
            },
        }
    )


Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]


def _incoming_request_id(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name == b"x-request-id":
            candidate = value.decode("latin-1").strip()
            return candidate if _VALID_REQUEST_ID.match(candidate) else None
    return None


class RequestContextMiddleware:
    """Give every HTTP request an id (the caller's ``X-Request-ID`` when valid) and echo it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = _incoming_request_id(scope) or uuid.uuid4().hex[:16]
        token = _request_ctx.set(RequestContext(request_id=request_id))

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append((REQUEST_ID_HEADER.lower().encode(), request_id.encode()))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_with_id)
        # Not reset when the app raises, so the server's "Exception in ASGI application"
        # line still carries the request id; each request runs in its own task anyway.
        _request_ctx.reset(token)


class _Submitter(Protocol):
    def submit(self, fn: Callable[..., Any], /, *args: Any) -> Future[Any]: ...


def submit_logged[T](
    executor: _Submitter,
    logger: logging.Logger,
    what: str,
    fn: Callable[..., T],
    /,
    *args: Any,
) -> Future[T]:
    """Submit ``fn`` to a worker in a copy of the caller's context.

    The worker's lines keep the triggering request id, and an exception escaping
    ``fn`` is logged at ERROR with its traceback before the future records it.
    """
    ctx = contextvars.copy_context()

    def run() -> T:
        try:
            return fn(*args)
        except Exception:
            logger.exception("background job failed: %s", what)
            raise

    return executor.submit(ctx.run, run)
