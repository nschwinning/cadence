"""Which assets are in a list."""

from __future__ import annotations

from collections.abc import Collection

from sqlalchemy import exists
from sqlalchemy.sql.expression import ColumnElement

from cadence.assets.category import AssetList
from cadence.assets.models import Asset, AssetListEntry


def in_lists(lists: Collection[AssetList]) -> ColumnElement[bool]:
    """Condition for the assets of any of these lists."""
    return exists().where(
        AssetListEntry.asset_id == Asset.id,
        AssetListEntry.list.in_([asset_list.value for asset_list in lists]),
    )


def entry_of(asset: Asset, asset_list: AssetList) -> AssetListEntry | None:
    """The asset's entry in this list, or ``None`` when it is not in it."""
    return next((entry for entry in asset.lists if entry.list == asset_list.value), None)


def is_kept(asset: Asset, lists: Collection[AssetList]) -> bool:
    """Whether one of these lists has the asset and is not removing it."""
    return any(
        entry.list in lists and entry.removal_requested_at is None for entry in asset.lists
    )
