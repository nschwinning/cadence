"""Domain errors for savings plans; the router maps each to an HTTP status."""

from __future__ import annotations


class SavingsPlanError(Exception):
    """Base class for savings-plan errors."""


class InvalidSavingsPlanError(SavingsPlanError):
    """The plan's amount, frequency or day is invalid (422)."""


class SavingsPlanNotFoundError(SavingsPlanError):
    """The session has no savings plan (404)."""


class SavingsPlanExistsError(SavingsPlanError):
    """The session already has a savings plan (409)."""


class SavingsPlanNotAllowedError(SavingsPlanError):
    """The session cannot have its plan set up or changed: stopped, archived or not AI (409)."""
