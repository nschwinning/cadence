"""Router aggregation. Each resource exposes a ``<name>_router``."""

from cadence.api.routers.account import router as account_router
from cadence.api.routers.admin import router as admin_router
from cadence.api.routers.ai_portfolio import router as ai_portfolio_router
from cadence.api.routers.assets import router as assets_router
from cadence.api.routers.backtests import router as backtests_router
from cadence.api.routers.bot_orchestrators import router as bot_orchestrators_router
from cadence.api.routers.bots import router as bots_router
from cadence.api.routers.credentials import (
    me_credentials_router,
    platform_credentials_router,
)
from cadence.api.routers.dashboard import router as dashboard_router
from cadence.api.routers.health import router as health_router
from cadence.api.routers.paper_trading import router as paper_trading_router
from cadence.api.routers.portfolios import router as portfolios_router
from cadence.api.routers.price_ml import router as price_ml_router
from cadence.api.routers.recommendations import router as recommendations_router
from cadence.api.routers.savings_plans import router as savings_plans_router
from cadence.api.routers.savings_plans import (
    session_router as savings_plan_session_router,
)
from cadence.api.routers.system import me_router
from cadence.api.routers.system import router as system_router
from cadence.api.routers.technical_indicators import (
    router as technical_indicators_router,
)
from cadence.api.routers.universe import router as universe_router
from cadence.api.routers.universe import universes_router
from cadence.api.routers.watchlist import router as watchlist_router

__all__ = [
    "account_router",
    "admin_router",
    "ai_portfolio_router",
    "assets_router",
    "backtests_router",
    "bot_orchestrators_router",
    "bots_router",
    "dashboard_router",
    "health_router",
    "me_credentials_router",
    "me_router",
    "paper_trading_router",
    "platform_credentials_router",
    "portfolios_router",
    "price_ml_router",
    "recommendations_router",
    "savings_plan_session_router",
    "savings_plans_router",
    "system_router",
    "technical_indicators_router",
    "universe_router",
    "universes_router",
    "watchlist_router",
]
