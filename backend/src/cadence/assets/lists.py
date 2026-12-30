"""Which assets are in a list."""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import exists, or_
from sqlalchemy.sql.expression import ColumnElement

from cadence.assets.category import UNIVERSE_LISTS, AssetCategory, AssetList
from cadence.assets.models import Asset, AssetListEntry


def in_lists(lists: Collection[AssetList]) -> ColumnElement[bool]:
    """Condition for the assets of any of these lists; each universe includes all crypto."""
    is_member = exists().where(
        AssetListEntry.asset_id == Asset.id,
        AssetListEntry.list.in_([asset_list.value for asset_list in lists]),
    )
    if _includes_universe(lists):
        return or_(is_member, Asset.category == AssetCategory.CRYPTO.value)
    return is_member


def entry_of(asset: Asset, asset_list: AssetList) -> AssetListEntry | None:
    """The asset's entry in this list, or ``None`` when it is not in it."""
    return next((entry for entry in asset.lists if entry.list == asset_list.value), None)


def is_kept(asset: Asset, lists: Collection[AssetList]) -> bool:
    """Whether one of these lists has the asset and is not removing it."""
    if asset.category == AssetCategory.CRYPTO.value:
        return _includes_universe(lists)
    return any(
        entry.list in lists and entry.removal_requested_at is None for entry in asset.lists
    )


def _includes_universe(lists: Collection[AssetList]) -> bool:
    return any(asset_list in UNIVERSE_LISTS for asset_list in lists)
