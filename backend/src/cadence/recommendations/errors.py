"""Domain errors for the asset-recommendations capability."""

from __future__ import annotations


class RecommendationError(Exception):
    """Base class for all recommendation-domain errors."""


class RecommendationValidationError(RecommendationError):
    """The requested run parameters are invalid (bad count or categories)."""


class RunBlockedError(RecommendationError):
    """The requested run would do the work of a scheduled update that is on."""


class RunNotFoundError(RecommendationError):
    """No recommendation run with the requested id exists."""


class RecommendationAgentError(RecommendationError):
    """The recommender agent failed to produce a result (e.g. it timed out)."""
