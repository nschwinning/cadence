"""Domain errors for the assets capability.

These decouple the service/router from provider-specific failures. The router
maps each to a distinct HTTP status code.
"""

from __future__ import annotations


class AssetError(Exception):
    """Base class for all assets-domain errors."""


class UnknownTickerError(AssetError):
    """The provider returned no usable data for the requested ticker."""


class MarketDataUnavailableError(AssetError):
    """The provider or an FX conversion was unavailable (transient failure)."""


class DuplicateAssetError(AssetError):
    """An asset with the same ticker already exists in the universe."""


class UnsupportedCategoryError(AssetError):
    """The instrument's category is not tradeable (only stock and crypto are)."""


class UntradeableTickerError(AssetError):
    """The brokerage (Alpaca) does not list the asset as tradable.

    Typically a non-US listing (e.g. ``BAYN.DE``) that Alpaca cannot route orders
    for; the US listing/ADR should be used instead.
    """


class AssetNotFoundError(AssetError):
    """No asset with the requested ticker exists in the stored universe."""


class PinNotAllowedError(AssetError):
    """Only universe stocks can be pinned."""


class AssetBeingRemovedError(AssetError):
    """The stock is being removed, so it can no longer be pinned."""


class AssetEvaluationUnavailableError(AssetError):
    """The AI universe evaluation could not be generated.

    Raised when the evaluation agent is unreachable, times out, or returns no
    usable result. Any existing stored evaluation is left untouched.
    """
