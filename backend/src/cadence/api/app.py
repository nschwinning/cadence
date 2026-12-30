"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from cadence.agents import configure_model_gateway
from cadence.ai_portfolio.background import cleanup_orphaned_events_on_startup
from cadence.api.routers import (
    account_router,
    admin_router,
    ai_portfolio_router,
    assets_router,
    backtests_router,
    bot_orchestrators_router,
    bots_router,
    dashboard_router,
    health_router,
    me_credentials_router,
    me_router,
    paper_trading_router,
    platform_credentials_router,
    portfolios_router,
    price_ml_router,
    recommendations_router,
    savings_plan_session_router,
    savings_plans_router,
    system_router,
    technical_indicators_router,
    universe_router,
    universes_router,
    watchlist_router,
)
from cadence.auth import authorize
from cadence.backtests.background import (
    cleanup_orphaned_runs_on_startup as cleanup_orphaned_backtests_on_startup,
)
from cadence.backtests.background import shutdown_backtest_runner
from cadence.bot_orchestrator.background import (
    cleanup_orphaned_runs_on_startup as cleanup_orphaned_orchestrator_runs_on_startup,
)
from cadence.config import settings
from cadence.credentials.errors import (
    InvalidKeyPayloadError,
    KeyChangeBlockedError,
    KeyRejectedError,
    MissingKeysError,
)
from cadence.credentials.startup import prepare_credentials
from cadence.logging_config import RequestContextMiddleware, configure_logging
from cadence.recommendations.background import cleanup_orphaned_runs_on_startup
from cadence.technical_indicators.background import (
    cleanup_orphaned_runs_on_startup as cleanup_orphaned_indicator_runs_on_startup,
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Application lifespan. Schema is owned by Alembic; no table creation here.

    On startup, any recommendation run, AI portfolio event, indicator run,
    orchestrator decision run or backtest left non-terminal by a prior process (e.g. a
    restart mid-job) is marked failed so it never appears stuck.
    """
    if not settings.AUTH_ENABLED:
        logger.warning(
            "AUTH_ENABLED is false: the API is open to anyone who can reach it. "
            "Use this only for local development."
        )
    # Refuses to start when stored keys exist but CADENCE_SECRETS_KEY cannot read them.
    prepare_credentials()
    cleanup_orphaned_runs_on_startup()
    cleanup_orphaned_events_on_startup()
    cleanup_orphaned_indicator_runs_on_startup()
    cleanup_orphaned_orchestrator_runs_on_startup()
    cleanup_orphaned_backtests_on_startup()
    yield
    shutdown_backtest_runner()


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    configure_logging(settings)
    # Register the LiteLLM model-gateway as the SDK's default client when a proxy
    # endpoint is configured. No-op (SDK keeps its implicit OpenAI client) when
    # LITELLM_BASE_URL is empty, so the disabled path and tests are unaffected.
    configure_model_gateway()

    app = FastAPI(
        title=settings.APP_NAME,
        version=settings.APP_VERSION,
        lifespan=lifespan,
        # Every route authenticates and checks its role (health and cron routes are
        # exempt inside ``authorize``); see :mod:`cadence.auth`.
        dependencies=[Depends(authorize)],
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # Added last so it is the outermost layer and every response carries the id.
    app.add_middleware(RequestContextMiddleware)

    @app.exception_handler(ConnectionError)
    async def _broker_unavailable(
        request: Request, exc: ConnectionError
    ) -> JSONResponse:
        """Map a brokerage transport/config failure to 503.

        The broker (Alpaca) raises ``ConnectionError`` when it is unconfigured or
        unreachable — including while FastAPI resolves ``Depends(get_broker)``,
        before the endpoint body runs — so an app-level handler is the only place
        that reliably catches it. Tradability is hard-required, so an add that
        cannot reach the broker is unavailable, not a client error.
        """
        logger.warning(
            "broker unavailable: %s %s answered 503: %s", request.method, request.url.path, exc
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"detail": str(exc) or "Brokerage is unavailable"},
        )

    @app.exception_handler(MissingKeysError)
    async def _missing_keys(request: Request, exc: MissingKeysError) -> JSONResponse:
        """Map work that lacks provider keys to 409 ``missing_keys``.

        Raised before anything is written — including while FastAPI resolves a client
        dependency — so the web app can prompt the user to add the named keys.
        """
        return JSONResponse(
            status_code=status.HTTP_409_CONFLICT,
            content={
                "code": "missing_keys",
                "missing": [provider.value for provider in exc.providers],
                "platform": exc.platform,
                "detail": (
                    f"{exc}. An admin must add them on the Admin page."
                    if exc.platform
                    else f"{exc}. Add your keys in Settings."
                ),
            },
        )

    @app.exception_handler(KeyChangeBlockedError)
    async def _key_change_blocked(request: Request, exc: KeyChangeBlockedError) -> JSONResponse:
        return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={"detail": str(exc)})

    @app.exception_handler(KeyRejectedError)
    @app.exception_handler(InvalidKeyPayloadError)
    async def _key_invalid(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, content={"detail": str(exc)}
        )

    # Health is unprefixed; resource routers mount under /api/v1.
    app.include_router(health_router)
    app.include_router(assets_router, prefix="/api/v1")
    app.include_router(dashboard_router, prefix="/api/v1")
    app.include_router(recommendations_router, prefix="/api/v1")
    app.include_router(portfolios_router, prefix="/api/v1")
    app.include_router(paper_trading_router, prefix="/api/v1")
    app.include_router(savings_plan_session_router, prefix="/api/v1")
    app.include_router(savings_plans_router, prefix="/api/v1")
    app.include_router(ai_portfolio_router, prefix="/api/v1")
    app.include_router(bots_router, prefix="/api/v1")
    app.include_router(bot_orchestrators_router, prefix="/api/v1")
    app.include_router(backtests_router, prefix="/api/v1")
    app.include_router(technical_indicators_router, prefix="/api/v1")
    app.include_router(price_ml_router, prefix="/api/v1")
    app.include_router(system_router, prefix="/api/v1")
    app.include_router(me_router, prefix="/api/v1")
    app.include_router(me_credentials_router, prefix="/api/v1")
    app.include_router(account_router, prefix="/api/v1")
    app.include_router(admin_router, prefix="/api/v1")
    app.include_router(platform_credentials_router, prefix="/api/v1")
    app.include_router(universe_router, prefix="/api/v1")
    app.include_router(universes_router, prefix="/api/v1")
    app.include_router(watchlist_router, prefix="/api/v1")

    return app


app = create_app()
