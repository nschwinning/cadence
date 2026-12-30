import { Link, useLocation, useParams } from 'react-router-dom';
import axios from 'axios';
import { useAssetDetail, useSetAssetPinned } from '../../api/assets';
import { describeRequestError } from '../../api/errors';
import { useAssetIndicators } from '../../api/technicalIndicators';
import { RequireRole } from '../../auth/RequireRole';
import { BeingRemovedBadge, PinnedBadge } from '../../components/AssetMarks';
import { BUTTON_CLASS } from '../../components/Card';
import { CategoryBadge } from '../../components/CategoryBadge';
import { SectorBadge } from '../../components/SectorBadge';
import { FundamentalsPanel } from '../../components/FundamentalsPanel';
import { TechnicalPanel } from '../../components/TechnicalPanel';
import { assetsPath, parseUniverseKey, UNIVERSE_NAMES } from '../../lib/universes';
import type {
  AssetDetail,
  AssetDetailHistoryPoint,
  AssetListEntry,
  UniverseKey,
} from '../../types/api';

/**
 * Format a monetary value in the asset's native currency using the browser
 * locale. Falls back to a plain number + code if the currency is not recognised
 * by `Intl`. `null` → "—".
 */
function formatPrice(value: number | null, currency: string): string {
  if (value === null || Number.isNaN(value)) return '—';
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency,
    }).format(value);
  } catch {
    return `${value.toFixed(2)} ${currency}`;
  }
}

/** The daily change vs the previous close, as an absolute amount and a percentage. */
interface DailyChange {
  absolute: number;
  percent: number;
  direction: 'up' | 'down' | 'flat';
}

function computeChange(
  current: number | null,
  previous: number | null,
): DailyChange | null {
  if (
    current === null ||
    previous === null ||
    Number.isNaN(current) ||
    Number.isNaN(previous)
  ) {
    return null;
  }
  const absolute = current - previous;
  const percent = previous !== 0 ? (absolute / previous) * 100 : 0;
  const direction = absolute > 0 ? 'up' : absolute < 0 ? 'down' : 'flat';
  return { absolute, percent, direction };
}

const CHANGE_TEXT_CLASS: Record<DailyChange['direction'], string> = {
  up: 'text-emerald-700',
  down: 'text-red-700',
  flat: 'text-slate-600',
};

const CHANGE_SIGN: Record<DailyChange['direction'], string> = {
  up: '+',
  down: '−',
  flat: '',
};

const TREND_STROKE: Record<DailyChange['direction'], string> = {
  up: '#059669',
  down: '#dc2626',
  flat: '#64748b',
};

/**
 * A lightweight inline SVG sparkline of the price history. Kept dependency-free
 * (utility-only styling, native SVG) to match the app's conventions.
 */
function PriceSparkline({
  history,
  trend,
}: {
  history: AssetDetailHistoryPoint[];
  trend: DailyChange['direction'];
}) {
  if (history.length < 2) {
    return (
      <div className="flex h-40 items-center justify-center rounded border border-dashed border-slate-300 bg-slate-50 text-sm text-slate-400">
        Not enough price history to chart.
      </div>
    );
  }

  const width = 800;
  const height = 160;
  const pad = 8;
  const closes = history.map((p) => p.close);
  const min = Math.min(...closes);
  const max = Math.max(...closes);
  const span = max - min || 1;

  const points = history.map((p, i) => {
    const x = pad + (i / (history.length - 1)) * (width - 2 * pad);
    const y = pad + (1 - (p.close - min) / span) * (height - 2 * pad);
    return `${x.toFixed(2)},${y.toFixed(2)}`;
  });

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      className="h-40 w-full"
      role="img"
      aria-label={`Price history over the last ${history.length} data points`}
    >
      <polyline
        points={points.join(' ')}
        fill="none"
        stroke={TREND_STROKE[trend]}
        strokeWidth={2}
        strokeLinecap="round"
        strokeLinejoin="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

/**
 * Where the user navigated to this detail page from. Carried on the router link
 * `state` so the back link returns to the originating list. Defaults to the
 * assets page when unknown (direct load, refresh, or any other entry point).
 */
type DetailOrigin =
  | { readonly page: 'watchlist' }
  | { readonly page: 'assets'; readonly universe: UniverseKey };

function parseOrigin(state: unknown): DetailOrigin {
  if (typeof state !== 'object' || state === null) return { page: 'assets', universe: 'sp500' };
  if ('from' in state && state.from === 'watchlist') return { page: 'watchlist' };
  return {
    page: 'assets',
    universe: parseUniverseKey('universe' in state ? state.universe : null),
  };
}

function backTarget(from: DetailOrigin): { to: string; label: string } {
  return from.page === 'watchlist'
    ? { to: '/watchlist', label: 'Back to watchlist' }
    : { to: assetsPath(from.universe), label: 'Back to assets' };
}

function BackLink({ from }: { from: DetailOrigin }) {
  const { to, label } = backTarget(from);
  return (
    <Link
      to={to}
      className="inline-flex items-center gap-1 text-sm font-medium text-emerald-700 hover:text-emerald-800 hover:underline"
    >
      <span aria-hidden="true">←</span> {label}
    </Link>
  );
}

/** Two-column core-facts item. */
function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
        {label}
      </dt>
      <dd className="text-sm text-slate-900">{value}</dd>
    </div>
  );
}

/**
 * The short-window technical-indicator section for the detail page. Fetches the
 * per-asset profile independently of the detail read so a technical load error
 * surfaces a message here without blocking the rest of the page.
 */
function TechnicalSection({ ticker }: { ticker: string }) {
  const { data, isPending, isError, refetch, isFetching } =
    useAssetIndicators(ticker);

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <h2 className="text-lg font-semibold text-slate-900">
        Technical indicators
      </h2>
      <div className="mt-4">
        {isPending ? (
          <p role="status" aria-live="polite" className="text-sm text-slate-500">
            Loading technical indicators…
          </p>
        ) : isError ? (
          <div
            role="alert"
            className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800"
          >
            <p className="font-semibold">
              Could not load technical indicators.
            </p>
            <button
              type="button"
              onClick={() => refetch()}
              disabled={isFetching}
              className="mt-2 inline-flex rounded border border-red-300 px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-100 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isFetching ? 'Retrying…' : 'Retry'}
            </button>
          </div>
        ) : (
          <TechnicalPanel indicator={data.indicator} minBars={data.min_bars} />
        )}
      </div>
    </div>
  );
}

/** Pins a universe stock, so that the monthly update keeps it, or unpins it. */
function PinControl({
  assetId,
  universe,
  isPinned,
}: {
  readonly assetId: number;
  readonly universe: UniverseKey;
  readonly isPinned: boolean;
}) {
  const pin = useSetAssetPinned();
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <button
        type="button"
        className={BUTTON_CLASS}
        disabled={pin.isPending}
        aria-label={`${isPinned ? 'Unpin' : 'Pin'} in the ${UNIVERSE_NAMES[universe]} universe`}
        onClick={() => pin.mutate({ id: assetId, universe, isPinned: !isPinned })}
      >
        {isPinned ? 'Unpin' : 'Pin'}
      </button>
      <span className="text-slate-500">
        {isPinned
          ? 'The monthly update keeps this stock.'
          : 'The monthly update can remove this stock.'}
      </span>
      {pin.isError && (
        <p role="alert" className="w-full text-red-700">
          Could not change the pin. {describeRequestError(pin.error).message}
        </p>
      )}
    </div>
  );
}

function ListEntry({
  assetId,
  entry,
}: {
  readonly assetId: number;
  readonly entry: AssetListEntry;
}) {
  return (
    <li className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-2 text-sm font-medium text-slate-900">
        {entry.list === 'watchlist' ? 'Watchlist' : `${UNIVERSE_NAMES[entry.list]} universe`}
        {entry.is_pinned && <PinnedBadge />}
        {entry.removal_requested_at !== null && <BeingRemovedBadge />}
      </div>
      {entry.list !== 'watchlist' && entry.removal_requested_at === null && (
        <RequireRole role="admin">
          <PinControl assetId={assetId} universe={entry.list} isPinned={entry.is_pinned} />
        </RequireRole>
      )}
    </li>
  );
}

/** Every list the asset belongs to; crypto belongs to all universes. */
function Lists({ detail }: { readonly detail: AssetDetail }) {
  return (
    <section
      aria-labelledby="asset-lists-heading"
      className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm"
    >
      <h2 id="asset-lists-heading" className="text-lg font-semibold text-slate-900">
        Lists
      </h2>
      {detail.category === 'crypto' ? (
        <p className="mt-2 text-sm text-slate-700">Available in every universe.</p>
      ) : (
        <ul className="mt-3 divide-y divide-slate-100">
          {detail.lists.map((entry) => (
            <ListEntry key={entry.list} assetId={detail.id} entry={entry} />
          ))}
        </ul>
      )}
    </section>
  );
}

function DetailView({
  detail,
  from,
}: {
  detail: AssetDetail;
  from: DetailOrigin;
}) {
  const change = computeChange(detail.current_price, detail.previous_close);
  const trend = change?.direction ?? 'flat';

  return (
    <section className="flex flex-col gap-6">
      <BackLink from={from} />

      {/* Header */}
      <header className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            {detail.name ?? detail.ticker}
          </h1>
          <CategoryBadge category={detail.category} />
          <SectorBadge sector={detail.sector} />
        </div>
        <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-slate-500">
          <span className="font-semibold text-slate-700">{detail.ticker}</span>
          {detail.exchange && (
            <>
              <span aria-hidden="true">·</span>
              <span>{detail.exchange}</span>
            </>
          )}
          <span aria-hidden="true">·</span>
          <span>{detail.currency}</span>
        </p>
      </header>

      <Lists detail={detail} />

      {/* Price + change */}
      <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-baseline gap-3">
          <span className="text-3xl font-bold tabular-nums text-slate-900">
            {formatPrice(detail.current_price, detail.currency)}
          </span>
          {change ? (
            <span
              className={`text-sm font-semibold tabular-nums ${CHANGE_TEXT_CLASS[change.direction]}`}
            >
              {CHANGE_SIGN[change.direction]}
              {formatPrice(Math.abs(change.absolute), detail.currency)} (
              {CHANGE_SIGN[change.direction]}
              {Math.abs(change.percent).toFixed(2)}%)
            </span>
          ) : (
            <span className="text-sm text-slate-500">Change unavailable</span>
          )}
        </div>
        <p className="mt-1 text-xs text-slate-500">
          Prices in {detail.currency}, as of {detail.snapshot_date}.
        </p>

        <div className="mt-6">
          <h2 className="mb-2 text-sm font-semibold text-slate-700">
            Price history
          </h2>
          <PriceSparkline history={detail.price_history} trend={trend} />
        </div>
      </div>

      {/* Core facts */}
      <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Core facts</h2>
        <dl className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
          <Fact label="Name" value={detail.name ?? '—'} />
          <Fact label="Ticker" value={detail.ticker} />
          <Fact label="Exchange" value={detail.exchange ?? '—'} />
          <Fact label="Currency" value={detail.currency} />
        </dl>
        {detail.short_description && (
          <p className="mt-6 max-w-3xl text-sm leading-relaxed text-slate-700">
            {detail.short_description}
          </p>
        )}
      </div>

      {/* Company information */}
      <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">
          Company information
        </h2>
        <dl className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <Fact label="Country" value={detail.country ?? '—'} />
          <Fact label="City" value={detail.city ?? '—'} />
          <Fact
            label="Employees"
            value={
              detail.employees !== null
                ? detail.employees.toLocaleString()
                : '—'
            }
          />
          <Fact
            label="Volume"
            value={detail.volume !== null ? detail.volume.toLocaleString() : '—'}
          />
          <Fact
            label="Avg volume"
            value={
              detail.avg_volume !== null
                ? detail.avg_volume.toLocaleString()
                : '—'
            }
          />
          <div className="flex flex-col gap-0.5">
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Website
            </dt>
            <dd className="text-sm text-slate-900">
              {detail.website ? (
                <a
                  href={detail.website}
                  target="_blank"
                  rel="noreferrer"
                  className="text-emerald-700 hover:text-emerald-800 hover:underline"
                >
                  {detail.website}
                </a>
              ) : (
                '—'
              )}
            </dd>
          </div>
        </dl>
      </div>

      {/* Fundamentals (from the detail read; unavailable when absent) */}
      <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Fundamentals</h2>
        <div className="mt-4">
          <FundamentalsPanel fundamentals={detail.fundamentals} />
        </div>
      </div>

      {/* Technical indicators (fetched separately; errors don't block the page) */}
      <TechnicalSection ticker={detail.ticker} />
    </section>
  );
}

export function AssetDetailPage() {
  const { ticker = '' } = useParams<{ ticker: string }>();
  const from = parseOrigin(useLocation().state);
  const { data, isPending, isError, error, refetch, isFetching } =
    useAssetDetail(ticker);

  if (isPending) {
    return (
      <section className="flex flex-col gap-6">
        <BackLink from={from} />
        <p role="status" aria-live="polite" className="text-slate-500">
          Loading asset details…
        </p>
        <div
          aria-hidden="true"
          className="h-56 w-full animate-pulse rounded-lg border border-slate-200 bg-slate-100"
        />
      </section>
    );
  }

  if (isError) {
    const notFound = axios.isAxiosError(error) && error.response?.status === 404;

    if (notFound) {
      return (
        <section className="flex flex-col gap-6">
          <BackLink from={from} />
          <div
            role="alert"
            className="max-w-xl rounded-lg border border-slate-200 bg-white p-6 shadow-sm"
          >
            <h1 className="text-xl font-bold text-slate-900">Asset not found</h1>
            <p className="mt-2 text-sm text-slate-600">
              <span className="font-semibold">{ticker}</span> is in no
              universe and not on the watchlist. Add it from the assets page to view its details.
            </p>
            <div className="mt-4">
              <Link
                to="/assets"
                className="inline-flex rounded bg-emerald-500 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-600"
              >
                Go to assets
              </Link>
            </div>
          </div>
        </section>
      );
    }

    return (
      <section className="flex flex-col gap-6">
        <BackLink from={from} />
        <div
          role="alert"
          className="max-w-xl rounded-lg border border-red-300 bg-red-50 p-6 shadow-sm"
        >
          <h1 className="text-xl font-bold text-red-800">
            Could not load details right now
          </h1>
          <p className="mt-2 text-sm text-red-800">
            The market data for{' '}
            <span className="font-semibold">{ticker}</span> is temporarily
            unavailable. Please try again in a moment.
          </p>
          <div className="mt-4">
            <button
              type="button"
              onClick={() => refetch()}
              disabled={isFetching}
              className="inline-flex rounded bg-emerald-500 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-600 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isFetching ? 'Retrying…' : 'Retry'}
            </button>
          </div>
        </div>
      </section>
    );
  }

  return <DetailView detail={data} from={from} />;
}

export default AssetDetailPage;
