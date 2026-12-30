"""Build-job parameters for the AI-portfolio service.

:class:`AIBuildParams` is the frozen request payload persisted on a build event's
``request_payload`` and reconstructed from it. Kept in its own module so both the
build flow and the event-CRUD layer can depend on it without importing the flows.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from cadence.ai_portfolio.constants import AI_STRATEGY_KEY
from cadence.assets.category import AssetScope, UniverseKey
from cadence.config import settings
from cadence.paper_trading.constants import RebalanceCadence
from cadence.savings_plans.schedule import SavingsPlanTerms


@dataclass(frozen=True)
class AIBuildParams:
    """Inputs for a build job, persisted on the event's ``request_payload``.

    The build allocates over the entire current asset universe (with bounded
    discovery), so no ticker list or per-asset/position caps are accepted.
    ``strategy_key`` says who manages the portfolio; a rules-based one has no model
    and no risk profile.
    """

    strategy_key: str = AI_STRATEGY_KEY
    allocated_capital: float = 10000.0
    risk_profile: str | None = "balanced"
    asset_types: str = AssetScope.BOTH.value
    benchmark: str = settings.DEFAULT_BENCHMARK
    model: str | None = settings.AI_PORTFOLIO_MODEL
    use_technical_indicators: bool = False
    stop_loss_enabled: bool = False
    stop_loss_pct: float | None = None
    risk_guardrails_enabled: bool = False
    max_allocation_pct: float | None = None
    max_asset_class_pct: float | None = None
    min_positions: int | None = None
    max_invested_pct: float | None = None
    learning_feedback_enabled: bool = False
    learning_feedback_window: int | None = None
    use_fundamentals: bool = False
    use_price_ml: bool = False
    use_news_sentiment: bool = False
    include_watchlist: bool = False
    universe: str = UniverseKey.SP500.value
    churn_control_enabled: bool = False
    churn_min_trade_usd: float = 100.0
    churn_drift_band_pct: float = 0.02
    churn_min_holding_days: int = 5
    rebalance_cadence: str = RebalanceCadence.DAILY.value
    savings_plan: SavingsPlanTerms | None = None

    def to_payload(self) -> dict[str, Any]:
        return {
            "strategy_key": self.strategy_key,
            "allocated_capital": self.allocated_capital,
            "risk_profile": self.risk_profile,
            "asset_types": self.asset_types,
            "benchmark": self.benchmark,
            "model": self.model,
            "use_technical_indicators": self.use_technical_indicators,
            "stop_loss_enabled": self.stop_loss_enabled,
            "stop_loss_pct": self.stop_loss_pct,
            "risk_guardrails_enabled": self.risk_guardrails_enabled,
            "max_allocation_pct": self.max_allocation_pct,
            "max_asset_class_pct": self.max_asset_class_pct,
            "min_positions": self.min_positions,
            "max_invested_pct": self.max_invested_pct,
            "learning_feedback_enabled": self.learning_feedback_enabled,
            "learning_feedback_window": self.learning_feedback_window,
            "use_fundamentals": self.use_fundamentals,
            "use_price_ml": self.use_price_ml,
            "use_news_sentiment": self.use_news_sentiment,
            "include_watchlist": self.include_watchlist,
            "universe": self.universe,
            "churn_control_enabled": self.churn_control_enabled,
            "churn_min_trade_usd": self.churn_min_trade_usd,
            "churn_drift_band_pct": self.churn_drift_band_pct,
            "churn_min_holding_days": self.churn_min_holding_days,
            "rebalance_cadence": self.rebalance_cadence,
            "savings_plan": (
                None if self.savings_plan is None else self.savings_plan.to_payload()
            ),
        }

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> AIBuildParams:
        raw_pct = payload.get("stop_loss_pct")
        max_asset = payload.get("max_allocation_pct")
        max_class = payload.get("max_asset_class_pct")
        min_pos = payload.get("min_positions")
        max_inv = payload.get("max_invested_pct")
        learn_window = payload.get("learning_feedback_window")
        plan = payload.get("savings_plan")
        risk_profile = payload.get("risk_profile", "balanced")
        model = payload.get("model", settings.AI_PORTFOLIO_MODEL)
        return cls(
            # Requests stored before rules-based portfolios existed name no key.
            strategy_key=str(payload.get("strategy_key", AI_STRATEGY_KEY)),
            allocated_capital=float(payload.get("allocated_capital", 10000.0)),
            risk_profile=None if risk_profile is None else str(risk_profile),
            asset_types=str(payload.get("asset_types", AssetScope.BOTH.value)),
            benchmark=str(payload.get("benchmark", settings.DEFAULT_BENCHMARK)),
            model=None if model is None else str(model),
            use_technical_indicators=bool(
                payload.get("use_technical_indicators", False)
            ),
            stop_loss_enabled=bool(payload.get("stop_loss_enabled", False)),
            stop_loss_pct=None if raw_pct is None else float(raw_pct),
            risk_guardrails_enabled=bool(
                payload.get("risk_guardrails_enabled", False)
            ),
            max_allocation_pct=None if max_asset is None else float(max_asset),
            max_asset_class_pct=None if max_class is None else float(max_class),
            min_positions=None if min_pos is None else int(min_pos),
            max_invested_pct=None if max_inv is None else float(max_inv),
            learning_feedback_enabled=bool(
                payload.get("learning_feedback_enabled", False)
            ),
            learning_feedback_window=(
                None if learn_window is None else int(learn_window)
            ),
            use_fundamentals=bool(payload.get("use_fundamentals", False)),
            use_price_ml=bool(payload.get("use_price_ml", False)),
            use_news_sentiment=bool(payload.get("use_news_sentiment", False)),
            include_watchlist=bool(payload.get("include_watchlist", False)),
            universe=str(payload.get("universe", UniverseKey.SP500.value)),
            churn_control_enabled=bool(payload.get("churn_control_enabled", False)),
            churn_min_trade_usd=float(payload.get("churn_min_trade_usd", 100.0)),
            churn_drift_band_pct=float(payload.get("churn_drift_band_pct", 0.02)),
            churn_min_holding_days=int(payload.get("churn_min_holding_days", 5)),
            rebalance_cadence=str(
                payload.get("rebalance_cadence", RebalanceCadence.DAILY.value)
            ),
            savings_plan=None if plan is None else SavingsPlanTerms.from_payload(plan),
        )
