"""SQLAlchemy 2.0 ORM model for the assets universe.

Schema is owned by Alembic; this model is the source of truth for autogenerate.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from cadence.assets.category import AssetCategory, UniverseKey
from cadence.assets.sector import Sector
from cadence.database import Base


class Asset(Base):
    """An asset in Cadence's curated universe with an eligibility snapshot.

    Monetary metrics are stored in USD (converted from the native ``currency``
    at add time). ``category`` and ``sector`` are each stored as their enum's
    string value (non-native enum) to keep migrations simple; ``sector`` is
    nullable ("no sector" is a valid state). ``criteria_results``
    holds the per-criterion evaluation as a JSONB list of
    ``{name, passed, value, threshold}`` objects.
    """

    __tablename__ = "assets"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(
        String, unique=True, index=True, nullable=False
    )
    name: Mapped[str | None] = mapped_column(String, nullable=True)
    # The brokerage's (Alpaca) canonical symbol for this asset, captured and
    # verified at add time (e.g. ``BRK.B`` for yfinance ``BRK-B``, ``BTC/USD``
    # for ``BTC-USD``). Nullable so any pre-existing rows remain valid; every new
    # asset populates it (add is rejected unless Alpaca confirms tradability).
    alpaca_symbol: Mapped[str | None] = mapped_column(
        String, nullable=True, index=True
    )
    # Whether the brokerage lets this asset trade in fractional share quantities,
    # captured from Alpaca at add time. Nullable (unknown) so pre-existing rows
    # remain valid and can be backfilled; the executor treats unknown/NULL as
    # non-fractionable (whole-share sizing), so the fractional path is strictly
    # opt-in per asset.
    fractionable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    category: Mapped[str] = mapped_column(
        SQLEnum(AssetCategory, native_enum=False, values_callable=lambda enum: [
            member.value for member in enum
        ]),
        nullable=False,
    )
    # Economic sector, stored as the provider's stable slug (non-native enum,
    # like ``category``). Nullable: reliably populated only for equities, so
    # "no sector" (crypto, most ETFs/funds) is a first-class state.
    sector: Mapped[str | None] = mapped_column(
        SQLEnum(Sector, native_enum=False, values_callable=lambda enum: [
            member.value for member in enum
        ]),
        nullable=True,
    )
    exchange: Mapped[str | None] = mapped_column(String, nullable=True)
    # Native trading currency (ISO code).
    currency: Mapped[str] = mapped_column(String, nullable=False)
    # Stable company-profile fields, captured from the provider at add time and
    # refreshed when the asset is re-added. All nullable: any field the provider
    # omits (and every asset added before this change) is stored as NULL. Unlike
    # the time-varying volumes on the daily snapshot, these are identity facts,
    # so they live here and can be aggregated directly (e.g. assets per country).
    country: Mapped[str | None] = mapped_column(Text, nullable=True, index=True)
    city: Mapped[str | None] = mapped_column(Text, nullable=True)
    employees: Mapped[int | None] = mapped_column(Integer, nullable=True)
    website: Mapped[str | None] = mapped_column(Text, nullable=True)
    market_cap_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    avg_daily_turnover_usd: Mapped[float | None] = mapped_column(Float, nullable=True)
    history_years: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_eligible: Mapped[bool] = mapped_column(Boolean, nullable=False)
    criteria_results: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    # A crypto asset is in no list (it belongs to every universe); a stock is in at least one.
    lists: Mapped[list[AssetListEntry]] = relationship(
        back_populates="asset",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="AssetListEntry.list",
        lazy="selectin",
    )
    snapshots: Mapped[list[AssetDailySnapshot]] = relationship(
        back_populates="asset",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    # At most one fundamentals record per asset (1:1). General-purpose: populated
    # for watchlist assets today, available to universe assets in a later change.
    fundamentals: Mapped[AssetFundamentals | None] = relationship(
        back_populates="asset",
        cascade="all, delete-orphan",
        passive_deletes=True,
        uselist=False,
    )


class AssetListEntry(Base):
    """That a stock is in a list, with its pin and its removal in that list only."""

    __tablename__ = "asset_lists"
    __table_args__ = (UniqueConstraint("asset_id", "list", name="uq_asset_lists_asset_list"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"), nullable=False
    )
    # One of cadence.assets.category.AssetList values.
    list: Mapped[str] = mapped_column(String, nullable=False, index=True)
    # A pinned universe stock is never removed by the monthly update.
    is_pinned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # Set when an update removed the stock from this list: it leaves the list once every
    # portfolio that must sell it has done so.
    removal_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    asset: Mapped[Asset] = relationship(back_populates="lists")


class AssetDailySnapshot(Base):
    """A per-asset, per-calendar-day snapshot backing the details view.

    Holds native-currency profile fields plus the price history as a JSONB
    array of ``{"date": "YYYY-MM-DD", "close": float}`` objects. One row per
    asset per UTC calendar day, enforced by the ``(asset_id, snapshot_date)``
    unique constraint, which doubles as the once-per-day cache key.
    """

    __tablename__ = "asset_daily_snapshot"
    __table_args__ = (
        UniqueConstraint(
            "asset_id",
            "snapshot_date",
            name="uq_asset_daily_snapshot_asset_date",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    # The UTC calendar day the snapshot data represents.
    snapshot_date: Mapped[date] = mapped_column(Date, nullable=False)
    # Native trading currency (ISO code), copied from the asset at fetch time.
    currency: Mapped[str] = mapped_column(String, nullable=False)
    current_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    previous_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    short_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Time-varying trading volumes backing the detail-page panel, captured from
    # the provider at fetch time. Both nullable: any field the provider omits is
    # stored as NULL. Volumes use BigInteger because share volumes routinely
    # exceed the 32-bit range. The stable profile fields (country, city,
    # employees, website) live on the ``Asset`` row, not here.
    volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    avg_volume: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    price_history: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False
    )
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    asset: Mapped[Asset] = relationship(back_populates="snapshots")


class AssetFundamentals(Base):
    """Company fundamentals for an asset, sourced from SEC EDGAR (1:1 with Asset).

    Raw storage only (no derived indicators or quality screen in this change).
    ``document`` holds the mostly-opaque figures the provider mapped from EDGAR
    facts — revenue, margin inputs, cash flow, earnings, and company details — as
    a JSONB object. ``status`` records whether the fetch produced usable data
    (``available``/``partial``/``unavailable``); ``source`` names the provider
    (``sec_edgar``). A row with ``status = unavailable`` records that a fetch was
    attempted but EDGAR had no CIK/facts or was unreachable, so creation still
    succeeded. ``cik`` is the resolved EDGAR identifier when known.
    """

    __tablename__ = "asset_fundamentals"
    __table_args__ = (
        UniqueConstraint("asset_id", name="uq_asset_fundamentals_asset"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(
        ForeignKey("assets.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    source: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    cik: Mapped[str | None] = mapped_column(String, nullable=True)
    document: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    asset: Mapped[Asset] = relationship(back_populates="fundamentals")


class AssetUniverseEvaluation(Base):
    """The current AI-authored evaluation of one asset universe.

    At most one row exists per universe: generating a new evaluation replaces the previous
    record (no history). ``narrative`` holds the markdown prose; ``strengths``,
    ``concerns``, and ``suggestions`` each hold a JSONB array of bullet strings.
    ``fingerprint`` is a content hash of the universe captured at generation
    time; a read recomputes it and reports the evaluation outdated when it
    differs. ``model`` records which AI model produced the content (nullable).
    """

    __tablename__ = "asset_universe_evaluation"
    __table_args__ = (UniqueConstraint("universe", name="uq_asset_universe_evaluation_universe"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    universe: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default=UniverseKey.SP500.value,
        server_default=UniverseKey.SP500.value,
    )
    narrative: Mapped[str] = mapped_column(Text, nullable=False)
    strengths: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    concerns: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    suggestions: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    # SHA-256 over the universe's mutable columns at generation time; recomputed
    # on read to detect that the universe has changed since (see service).
    fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    model: Mapped[str | None] = mapped_column(String, nullable=True)
    generated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
