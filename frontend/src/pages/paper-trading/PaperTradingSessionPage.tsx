import { useState, type ComponentProps, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  DEFAULT_SESSIONS_PARAMS,
  useSessions,
  useSessionTrades,
  useSessionRuns,
  useSessionPositions,
  useSessionOrderSync,
  useSessionKpis,
  useSessionSectorPerformance,
  useBenchmarks,
  useModels,
  useChangeSessionBenchmark,
  useChangeSessionChurnControl,
  useChangeSessionModel,
  useChangeSessionScope,
  useIncreaseSessionCapital,
} from '../../api/paperTrading';
import { describeRequestError } from '../../api/errors';
import { usePortfolio } from '../../api/portfolios';
import { useSessionEvents } from '../../api/aiPortfolio';
import {
  useRebalanceAction,
  RebalanceButton,
  RebalanceFeedback,
} from './SessionRebalanceCard';
import {
  useCloseAction,
  CloseButton,
  CloseFeedback,
} from './SessionCloseCard';
import {
  useArchiveAction,
  ArchiveButton,
  ArchiveFeedback,
} from './SessionArchiveCard';
import { SessionValueChart } from './SessionValueChart';
import { SessionSectorPerformanceCard } from './SessionSectorPerformanceCard';
import { SavingsPlanCard } from './SavingsPlanCard';
import { ModelPicker, modelDisplayName } from '../../components/ModelPicker';
import { Pagination } from '../../components/Pagination';
import { OrdersPanel } from '../../components/orders/OrdersPanel';
import { StatTile } from '../../components/dashboard/StatTile';
import { formatCurrency, formatPercent, formatQuantity } from '../../lib/format';
import {
  MAX_CHURN_DRIFT_BAND_POINTS,
  MAX_CHURN_MIN_HOLDING_DAYS,
  MAX_CHURN_MIN_TRADE_USD,
  churnDraftErrors,
  churnDraftFromSession,
  churnDraftToValues,
  churnRuleLines,
  type ChurnDraft,
} from '../../lib/churnControl';
import { isRulesBased, managerLabel } from '../../lib/portfolioManager';
import type {
  AIPortfolioEvent,
  ClosedPosition,
  ModelCatalogEntry,
  PaperTrade,
  PaperTradingSession,
  SessionRun,
  SessionSectorPerformance,
} from '../../types/api';
import { useHasRole } from '../../auth/useRoles';
import { useIsOwn } from '../../api/me';
import { ownerLabel } from '../../components/AllUsersToggle';
import { UNIVERSE_NAMES } from '../../lib/universes';
import { WatchlistIndexHint } from '../portfolios/buildFormControls';

/** The supported asset scopes with their human-readable labels. */
const SCOPE_OPTIONS: { value: 'stocks' | 'crypto' | 'both'; label: string }[] = [
  { value: 'stocks', label: 'Stocks only' },
  { value: 'crypto', label: 'Crypto only' },
  { value: 'both', label: 'Stocks & crypto' },
];

const SCOPE_LABELS: Record<string, string> = Object.fromEntries(
  SCOPE_OPTIONS.map((o) => [o.value, o.label]),
);

/** The two asset classes a position can belong to, mirroring the backend split. */
type HeldAssetClass = 'equity' | 'crypto';

/** The asset classes a scope permits to be held. */
function scopeAllows(scope: string): HeldAssetClass[] {
  if (scope === 'stocks') return ['equity'];
  if (scope === 'crypto') return ['crypto'];
  return ['equity', 'crypto'];
}

/**
 * Derive which asset classes the session currently holds from its by-category
 * performance (a category is held when its market value is positive). Mirrors the
 * backend split: the `crypto` category is the crypto class, everything else is
 * equity. Returns `null` when the attribution has not loaded yet, so callers can
 * fall back to warning on any narrowing.
 */
function heldAssetClasses(
  perf: SessionSectorPerformance | undefined,
): HeldAssetClass[] | null {
  if (!perf) return null;
  const held = new Set<HeldAssetClass>();
  for (const group of perf.by_category) {
    if (group.market_value > 0) {
      held.add(group.key === 'crypto' ? 'crypto' : 'equity');
    }
  }
  return [...held];
}

/**
 * The `signal_type` / `run_trigger` value the backend records for a stop-out.
 * Kept in sync with the backend `STOP_LOSS_SIGNAL_TYPE` / `STOP_LOSS_RUN_TRIGGER`
 * constants so stop-loss activity can be badged in the trades and runs tables.
 */
const STOP_LOSS_MARKER = 'stop_loss';

/**
 * Start of the values the backend records when a portfolio sells a stock removed from the
 * watchlist or the universe; a sale booked after its run has a suffix.
 */
const REMOVAL_LABELS = [
  { prefix: 'watchlist_removal', label: 'Watchlist removal' },
  { prefix: 'universe_removal', label: 'Universe removal' },
] as const;

// Fixed page sizes for the session-detail tables (not user-adjustable): AI events
// and runs are lower-volume, so they page 5 at a time; trades and closed positions
// page 10. Page 1 shows the most-recent rows (the reads are newest-first).
const EVENTS_PAGE_SIZE = 5;
const RUNS_PAGE_SIZE = 5;
const TRADES_PAGE_SIZE = 10;
const POSITIONS_PAGE_SIZE = 10;

/** Format an ISO timestamp for display, or an em dash when absent. */
function ts(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : '—';
}

/** Format a fraction (0.25) as a whole-number percentage ("25%"), or an em dash. */
function pct(value: number | null | undefined): string {
  return value == null ? '—' : `${(value * 100).toFixed(0)}%`;
}

/** The per-class cap only applies to a two-class (both) scope. */
function classCapLabel(
  assetTypes: string,
  cap: number | null | undefined,
): string {
  if (assetTypes !== 'both') return 'Not applicable';
  return cap == null ? 'None' : pct(cap);
}

/** Human label for a rebalance cadence; defaults to Daily when unrecorded. */
function cadenceLabel(value: string | null | undefined): string {
  switch (value) {
    case 'weekly':
      return 'Weekly';
    case 'monthly':
      return 'Monthly';
    default:
      return 'Daily';
  }
}

/**
 * Render the cause of a trade or run. Stop-losses and removals get a
 * distinct badge; anything else renders as plain text.
 */
function SignalCell({ value }: { value: string }) {
  if (value === STOP_LOSS_MARKER) {
    return (
      <span className="inline-flex items-center rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-medium text-amber-800">
        Stop-loss
      </span>
    );
  }
  const removal = REMOVAL_LABELS.find(({ prefix }) => value.startsWith(prefix));
  if (removal) {
    return (
      <span className="inline-flex items-center rounded-full bg-sky-100 px-2.5 py-0.5 text-xs font-medium text-sky-800">
        {removal.label}
      </span>
    );
  }
  return <>{value}</>;
}

/** Colour a P&L value green/red/neutral. */
function pnlClass(value: number): string {
  if (value > 0) return 'text-emerald-700';
  if (value < 0) return 'text-red-700';
  return 'text-slate-700';
}

const STATUS_STYLES: Record<string, string> = {
  active: 'bg-emerald-100 text-emerald-800',
  paused: 'bg-amber-100 text-amber-800',
  stopped: 'bg-slate-100 text-slate-700',
};

function StatusBadge({ status }: { status: string }) {
  const className = STATUS_STYLES[status] ?? 'bg-slate-100 text-slate-700';
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium capitalize ${className}`}
    >
      {status}
    </span>
  );
}

const EVENT_STATUS_STYLES: Record<string, string> = {
  queued: 'bg-slate-100 text-slate-700',
  running: 'bg-sky-100 text-sky-800',
  succeeded: 'bg-emerald-100 text-emerald-800',
  partial: 'bg-amber-100 text-amber-800',
  skipped: 'bg-slate-100 text-slate-600',
  failed: 'bg-red-100 text-red-800',
};

function EventStatusBadge({ status }: { status: string }) {
  const className = EVENT_STATUS_STYLES[status] ?? 'bg-slate-100 text-slate-700';
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium capitalize ${className}`}
    >
      {status}
    </span>
  );
}

function BackLink() {
  return (
    <Link
      to="/portfolios"
      className="inline-flex items-center gap-1 text-sm font-medium text-emerald-700 hover:text-emerald-800 hover:underline"
    >
      <span aria-hidden="true">←</span> Back to portfolios
    </Link>
  );
}

/** Generic panel wrapper with a header and consistent loading/empty/error states. */
/**
 * Small badge marking whether nearby figures are **live** (marked to market against
 * current quotes right now) or **end of day** (read from the latest stored snapshot,
 * i.e. the prior close). Purely informational: it explains why the live KPI tiles and
 * the end-of-day value chart can legitimately differ intraday. The explanatory text is
 * exposed as a `title` tooltip so hovering the badge reveals the reason.
 */
export function FreshnessBadge({ kind }: { kind: 'live' | 'eod' | 'intraday' }) {
  const live = kind === 'live';
  const label = live ? 'Live' : kind === 'intraday' ? 'Intraday' : 'End of day';
  const hint =
    kind === 'live'
      ? 'These figures are marked to market against current quotes, so they can differ from the end-of-day value chart intraday.'
      : kind === 'intraday'
        ? 'This chart shows per-tick intraday points; its latest point is the most recently captured tick, so it can lag the live performance tiles.'
        : 'This chart shows end-of-day snapshots; its latest point is the prior close, so it can lag the live performance tiles intraday.';
  const testId =
    kind === 'live'
      ? 'freshness-live'
      : kind === 'intraday'
        ? 'freshness-intraday'
        : 'freshness-eod';
  return (
    <span
      title={hint}
      data-testid={testId}
      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ${
        live ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'
      }`}
    >
      <span
        aria-hidden="true"
        className={`inline-block h-1.5 w-1.5 rounded-full ${
          live ? 'bg-emerald-500' : 'bg-slate-400'
        }`}
      />
      {label}
    </span>
  );
}

export function Panel({
  title,
  count,
  isPending,
  isError,
  isEmpty,
  emptyText,
  children,
  footer,
  badge,
  actions,
  error,
  onRetry,
}: {
  title: string;
  count?: number;
  isPending: boolean;
  isError: boolean;
  /** The failed request's error, used to explain why the panel could not load. */
  error?: unknown;
  /** Re-requests the panel's data; shows a Retry control in the error state. */
  onRetry?: () => void;
  isEmpty: boolean;
  emptyText: string;
  children: React.ReactNode;
  /** Optional card footer (e.g. pagination) shown below loaded content only. */
  footer?: React.ReactNode;
  /** Optional badge shown beside the title (e.g. a data-freshness indicator). */
  badge?: React.ReactNode;
  /** Optional controls shown right-aligned in the header (e.g. a sort selector). */
  actions?: React.ReactNode;
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white shadow-sm">
      <div className="flex items-baseline gap-3 border-b border-slate-200 p-4">
        <h2 className="text-lg font-semibold text-slate-900">{title}</h2>
        {badge}
        {!isPending && !isError && typeof count === 'number' && count > 0 && (
          <span className="text-sm text-slate-500">{count} total</span>
        )}
        {actions && <div className="ml-auto">{actions}</div>}
      </div>
      {isPending && (
        <p role="status" aria-live="polite" className="p-6 text-slate-500">
          Loading…
        </p>
      )}
      {isError && (
        <div
          role="alert"
          className="m-4 rounded border border-red-300 bg-red-50 p-4 text-sm text-red-800"
        >
          <p>Could not load {title.toLowerCase()}.</p>
          {error !== undefined && (
            <p className="mt-1">{describeRequestError(error).message}</p>
          )}
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="mt-2 rounded border border-red-300 bg-white px-3 py-1 text-sm font-medium text-red-800 hover:bg-red-100"
            >
              Retry
            </button>
          )}
        </div>
      )}
      {!isPending && !isError && isEmpty && (
        <p className="p-6 text-slate-500">{emptyText}</p>
      )}
      {!isPending && !isError && !isEmpty && (
        <>
          <div className="overflow-x-auto">{children}</div>
          {footer}
        </>
      )}
    </div>
  );
}

function TradesPanel({ sessionId }: { sessionId: string }) {
  const [page, setPage] = useState(0);
  const { data, isPending, isError, error, refetch } = useSessionTrades(sessionId, {
    limit: TRADES_PAGE_SIZE,
    offset: page * TRADES_PAGE_SIZE,
  });
  const trades = data?.items ?? [];
  const total = data?.total ?? 0;
  return (
    <Panel
      title="Trades"
      count={data?.total}
      isPending={isPending}
      isError={isError}
      error={error}
      onRetry={() => void refetch()}
      isEmpty={total === 0}
      emptyText="No trades recorded yet."
      footer={
        <Pagination
          page={page}
          pageSize={TRADES_PAGE_SIZE}
          total={total}
          onPageChange={setPage}
          label="trades"
        />
      }
    >
      <table className="w-full min-w-[760px] border-collapse text-sm">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
            <th className="px-4 py-3">Ticker</th>
            <th className="px-4 py-3">Side</th>
            <th className="px-4 py-3 text-right">Qty</th>
            <th className="px-4 py-3 text-right">Price</th>
            <th className="px-4 py-3 text-right">Notional</th>
            <th className="px-4 py-3">Signal</th>
            <th className="px-4 py-3">Status</th>
            <th className="px-4 py-3">Executed</th>
          </tr>
        </thead>
        <tbody>
          {trades.map((t: PaperTrade) => (
            <tr key={t.id} className="border-b border-slate-100 hover:bg-slate-50">
              <td className="px-4 py-3 font-semibold">
                <Link
                  to={`/assets/${t.ticker}`}
                  className="text-emerald-700 hover:underline"
                >
                  {t.ticker}
                </Link>
              </td>
              <td className="px-4 py-3 capitalize text-slate-700">{t.side}</td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {formatQuantity(t.quantity)}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {formatCurrency(t.price)}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {formatCurrency(t.notional)}
              </td>
              <td className="px-4 py-3 text-slate-700">
                <SignalCell value={t.signal_type} />
              </td>
              <td className="px-4 py-3 text-slate-700">{t.order_status}</td>
              <td className="px-4 py-3 text-slate-500">{ts(t.executed_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

function RunsPanel({ sessionId }: { sessionId: string }) {
  const [page, setPage] = useState(0);
  const { data, isPending, isError, error, refetch } = useSessionRuns(sessionId, {
    limit: RUNS_PAGE_SIZE,
    offset: page * RUNS_PAGE_SIZE,
  });
  const runs = data?.items ?? [];
  const total = data?.total ?? 0;
  return (
    <Panel
      title="Runs"
      count={data?.total}
      isPending={isPending}
      isError={isError}
      error={error}
      onRetry={() => void refetch()}
      isEmpty={total === 0}
      emptyText="No runs recorded yet."
      footer={
        <Pagination
          page={page}
          pageSize={RUNS_PAGE_SIZE}
          total={total}
          onPageChange={setPage}
          label="runs"
        />
      }
    >
      <table className="w-full min-w-[760px] border-collapse text-sm">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
            <th className="px-4 py-3">Run At</th>
            <th className="px-4 py-3">Trigger</th>
            <th className="px-4 py-3">Status</th>
            <th className="px-4 py-3 text-right">Scanned</th>
            <th className="px-4 py-3 text-right">Actionable</th>
            <th className="px-4 py-3 text-right">Executed</th>
            <th className="px-4 py-3 text-right">Skipped</th>
            <th className="px-4 py-3 text-right">Duration</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r: SessionRun) => (
            <tr key={r.id} className="border-b border-slate-100 hover:bg-slate-50">
              <td className="px-4 py-3">
                {r.ai_portfolio_event_id ? (
                  <Link
                    to={`/runs/${r.ai_portfolio_event_id}`}
                    className="text-emerald-700 hover:text-emerald-800 hover:underline focus:outline-none focus:ring-1 focus:ring-emerald-500"
                  >
                    {ts(r.run_at)}
                  </Link>
                ) : (
                  <span className="text-slate-500">{ts(r.run_at)}</span>
                )}
              </td>
              <td className="px-4 py-3 text-slate-700">
                <SignalCell value={r.run_trigger} />
              </td>
              <td className="px-4 py-3 text-slate-700">{r.status}</td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {r.signals_scanned}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {r.signals_actionable}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {r.orders_executed}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {r.orders_skipped}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-500">
                {r.duration_ms === null ? '—' : `${r.duration_ms} ms`}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

function PositionsPanel({ sessionId }: { sessionId: string }) {
  const [page, setPage] = useState(0);
  const { data, isPending, isError, error, refetch } = useSessionPositions(sessionId, {
    limit: POSITIONS_PAGE_SIZE,
    offset: page * POSITIONS_PAGE_SIZE,
  });
  const positions = data?.items ?? [];
  const total = data?.total ?? 0;
  return (
    <Panel
      title="Closed positions"
      count={data?.total}
      isPending={isPending}
      isError={isError}
      error={error}
      onRetry={() => void refetch()}
      isEmpty={total === 0}
      emptyText="No closed positions yet."
      footer={
        <Pagination
          page={page}
          pageSize={POSITIONS_PAGE_SIZE}
          total={total}
          onPageChange={setPage}
          label="closed positions"
        />
      }
    >
      <table className="w-full min-w-[760px] border-collapse text-sm">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
            <th className="px-4 py-3">Ticker</th>
            <th className="px-4 py-3 text-right">Qty</th>
            <th className="px-4 py-3 text-right">Entry</th>
            <th className="px-4 py-3 text-right">Exit</th>
            <th className="px-4 py-3 text-right">Realized P&amp;L</th>
            <th className="px-4 py-3 text-right">Return</th>
            <th className="px-4 py-3 text-right">Held</th>
            <th className="px-4 py-3">Exited</th>
          </tr>
        </thead>
        <tbody>
          {positions.map((p: ClosedPosition) => (
            <tr key={p.id} className="border-b border-slate-100 hover:bg-slate-50">
              <td className="px-4 py-3 font-semibold">
                <Link
                  to={`/assets/${p.ticker}`}
                  className="text-emerald-700 hover:underline"
                >
                  {p.ticker}
                </Link>
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {formatQuantity(p.quantity)}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {formatCurrency(p.entry_price)}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {formatCurrency(p.exit_price)}
              </td>
              <td
                className={`px-4 py-3 text-right tabular-nums font-medium ${pnlClass(p.realized_pnl)}`}
              >
                {formatCurrency(p.realized_pnl)}
              </td>
              <td
                className={`px-4 py-3 text-right tabular-nums font-medium ${pnlClass(p.return_pct)}`}
              >
                {(p.return_pct * 100).toFixed(2)}%
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-500">
                {p.holding_days}d
              </td>
              <td className="px-4 py-3 text-slate-500">{ts(p.exit_date)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

function EventsPanel({ sessionId, isRules }: { sessionId: string; isRules: boolean }) {
  const [page, setPage] = useState(0);
  const { data, isPending, isError, error, refetch } = useSessionEvents(sessionId, {
    limit: EVENTS_PAGE_SIZE,
    offset: page * EVENTS_PAGE_SIZE,
  });
  const events = data?.items ?? [];
  const total = data?.total ?? 0;
  return (
    <Panel
      title={isRules ? 'Events' : 'AI events'}
      count={total}
      isPending={isPending}
      isError={isError}
      error={error}
      onRetry={() => void refetch()}
      isEmpty={total === 0}
      emptyText={isRules ? 'No events yet.' : 'No AI events yet.'}
      footer={
        <Pagination
          page={page}
          pageSize={EVENTS_PAGE_SIZE}
          total={total}
          onPageChange={setPage}
          label="events"
        />
      }
    >
      <table className="w-full min-w-[640px] border-collapse text-sm">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
            <th className="px-4 py-3">Type</th>
            <th className="px-4 py-3">Status</th>
            <th className="px-4 py-3 text-right">Actions</th>
            <th className="px-4 py-3 text-right">Duration</th>
            <th className="px-4 py-3">Created</th>
            <th className="px-4 py-3">Error</th>
          </tr>
        </thead>
        <tbody>
          {events.map((e: AIPortfolioEvent) => (
            <tr key={e.id} className="border-b border-slate-100 hover:bg-slate-50">
              <td className="px-4 py-3 capitalize text-slate-700">
                {e.event_type}
              </td>
              <td className="px-4 py-3">
                <EventStatusBadge status={e.status} />
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {e.actions_taken?.length ?? 0}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-500">
                {e.duration_ms === null ? '—' : `${e.duration_ms} ms`}
              </td>
              <td className="px-4 py-3 text-slate-500">{ts(e.created_at)}</td>
              <td className="px-4 py-3 max-w-xs truncate text-red-700" title={e.error ?? undefined}>
                {e.error ?? '—'}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

function SessionHeader({
  session,
  sessionId,
}: {
  session: PaperTradingSession | undefined;
  sessionId: string;
}) {
  // Action state lives here so the buttons can sit in the header's upper-right
  // corner while their feedback (rebalance progress/result, close confirm
  // dialog/summary) flows full-width below the facts.
  const rebalance = useRebalanceAction(sessionId);
  const close = useCloseAction(sessionId, session?.status);
  const archive = useArchiveAction(sessionId, session);
  const { data: models } = useModels();
  const modelCatalog = Array.isArray(models) ? models : [];
  const canTrade = useHasRole('trader');
  // Actions need the trader role and ownership (admins only view others' portfolios).
  const isOwn = useIsOwn(session?.owner_user_id);
  const canAct = canTrade && isOwn;

  const actions = canAct ? (
    <div className="flex flex-wrap items-center gap-2">
      <RebalanceButton action={rebalance} />
      <CloseButton action={close} />
      <ArchiveButton action={archive} />
    </div>
  ) : null;
  const feedback =
    rebalance.hasFeedback || close.hasFeedback || archive.hasFeedback ? (
      <div className="mt-4 flex flex-col gap-3">
        <RebalanceFeedback action={rebalance} />
        <CloseFeedback action={close} />
        <ArchiveFeedback action={archive} />
      </div>
    ) : null;

  if (!session) {
    return (
      <header className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Session
          </h1>
          {actions}
        </div>
        {feedback}
      </header>
    );
  }
  const isRules = isRulesBased(session.strategy_key);
  return (
    <header className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-slate-900">
              {session.portfolio_name || managerLabel(session.strategy_key)}
            </h1>
            <p className="text-sm text-slate-500">{managerLabel(session.strategy_key)}</p>
          </div>
          <StatusBadge status={session.status} />
          {session.archived_at != null && (
            <span className="inline-flex items-center rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-500">
              Archived
            </span>
          )}
        </div>
        {actions}
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
        <div>
          <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Capital
          </dt>
          <dd className="text-sm text-slate-900">
            {formatCurrency(session.allocated_capital)}
          </dd>
        </div>
        <div>
          <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Schedule
          </dt>
          <dd className="text-sm text-slate-900">{session.schedule_mode}</dd>
        </div>
        <div>
          <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Rebalance cadence
          </dt>
          <dd className="text-sm text-slate-900">
            {cadenceLabel(session.rebalance_cadence)}
          </dd>
        </div>
        <div>
          <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Last run
          </dt>
          <dd className="text-sm text-slate-900">{ts(session.last_run_at)}</dd>
        </div>
        {!isRules && (
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Prompt version
            </dt>
            <dd className="text-sm text-slate-900">
              v{session.rebalance_prompt_version}
            </dd>
          </div>
        )}
        <div>
          <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Stop-loss
          </dt>
          <dd className="text-sm text-slate-900">
            {session.stop_loss_enabled && session.stop_loss_pct != null
              ? `${(session.stop_loss_pct * 100).toFixed(0)}% below avg cost`
              : 'Off'}
          </dd>
        </div>
        {!isRules && (
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Risk guardrails
            </dt>
            <dd className="text-sm text-slate-900">
              {session.risk_guardrails_enabled ? (
                <ul className="space-y-0.5">
                  <li>Max/asset: {pct(session.max_allocation_pct)}</li>
                  <li>
                    Max/class:{' '}
                    {classCapLabel(session.asset_types, session.max_asset_class_pct)}
                  </li>
                  <li>
                    Min positions:{' '}
                    {session.min_positions == null ? '—' : session.min_positions}
                  </li>
                  <li>Max invested: {pct(session.max_invested_pct)}</li>
                </ul>
              ) : (
                'Off'
              )}
            </dd>
          </div>
        )}
        <div>
          <ChurnControlSetting session={session} canAct={canAct} />
        </div>
        {!isRules && (
          <>
            <div>
              <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Learning feedback
              </dt>
              <dd className="text-sm text-slate-900">
                {session.learning_feedback_enabled
                  ? `On · ${
                      session.learning_feedback_window == null
                        ? '—'
                        : `${session.learning_feedback_window}-day window`
                    }`
                  : 'Off'}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Company fundamentals
              </dt>
              <dd className="text-sm text-slate-900">
                {session.use_fundamentals ? 'On' : 'Off'}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Price ML
              </dt>
              <dd className="text-sm text-slate-900">
                {session.use_price_ml ? 'On' : 'Off'}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                News sentiment
              </dt>
              <dd className="text-sm text-slate-900">
                {session.use_news_sentiment ? 'On' : 'Off'}
              </dd>
            </div>
            <div>
              <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                Technical indicators
              </dt>
              <dd className="text-sm text-slate-900">
                {session.use_technical_indicators ? 'On' : 'Off'}
              </dd>
            </div>
          </>
        )}
        {session.asset_types !== 'crypto' && (
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Universe
            </dt>
            <dd className="text-sm text-slate-900">{UNIVERSE_NAMES[session.universe]}</dd>
          </div>
        )}
        <div>
          <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Watchlist assets
          </dt>
          <dd className="text-sm text-slate-900">
            {session.include_watchlist ? 'On' : 'Off'}
          </dd>
          {session.include_watchlist && (
            <dd className="mt-1 text-xs text-slate-500">
              <WatchlistIndexHint universe={session.universe} />
            </dd>
          )}
        </div>
        {!isRules && session.model !== null && (
          <div>
            <ModelSwitcher
              sessionId={sessionId}
              current={session.model}
              catalog={modelCatalog}
              canAct={canAct && !session.archived_at}
            />
          </div>
        )}
        <div>
          <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            Scope
          </dt>
          <dd className="text-sm text-slate-900">
            {SCOPE_LABELS[session.asset_types] ?? session.asset_types}
          </dd>
        </div>
        <div>
          <BenchmarkSwitcher
            sessionId={sessionId}
            current={session.benchmark}
            canAct={canAct}
          />
        </div>
        {!isRules && (
          <div>
            <ScopeSwitcher sessionId={sessionId} current={session.asset_types} canAct={canAct} />
          </div>
        )}
        <div>
          <CapitalIncreaser sessionId={sessionId} canAct={canAct} />
        </div>
        {!isOwn && (
          <div>
            <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Owner
            </dt>
            <dd className="text-sm text-slate-900" data-testid="session-owner">
              {ownerLabel(session.owner)}
            </dd>
          </div>
        )}
      </dl>
      {feedback}
    </header>
  );
}

/** A P&L figure coloured green/red/neutral by sign. */
function PnlValue({ value }: { value: number }) {
  return <span className={pnlClass(value)}>{formatCurrency(value)}</span>;
}

/**
 * Session KPI tiles in two groups: "Performance" (value, cash, realised/unrealised
 * P&L, fees, daily average transaction cost, total return, Sharpe, benchmark and
 * excess return — ten tiles laid out five per row) and "Risk & trade quality"
 * (maximum drawdown, win rate, average win/loss, best/worst trade). Tiles read
 * "Not yet available" until their inputs exist (snapshots for the daily average
 * cost and drawdown; stored prices for the benchmark; closed positions for the
 * trade metrics). All tiles use the compact density.
 */
// Session KPI tiles are always rendered at the compact density.
function KpiTile(props: Omit<ComponentProps<typeof StatTile>, 'size'>) {
  return <StatTile size="compact" {...props} />;
}

function KpiRow({ sessionId, isRules }: { sessionId: string; isRules: boolean }) {
  const { data, isPending, isError } = useSessionKpis(sessionId);
  const { data: benchmarks } = useBenchmarks();

  if (isPending || isError || !data) {
    return (
      <div
        role={isError ? 'alert' : 'status'}
        aria-live="polite"
        className="rounded-lg border border-slate-200 bg-white p-6 text-slate-500 shadow-sm"
      >
        {isError ? 'Could not load performance KPIs.' : 'Loading performance…'}
      </div>
    );
  }

  const sharpe =
    data.sharpe_ratio === null ? 'Not yet available' : data.sharpe_ratio.toFixed(2);

  const catalog = Array.isArray(benchmarks) ? benchmarks : [];
  const benchmarkName =
    catalog.find((b) => b.id === data.benchmark)?.name ?? data.benchmark;

  const benchmarkReturn =
    data.benchmark_return_pct === null ? (
      'Not yet available'
    ) : (
      <span className={pnlClass(data.benchmark_return_pct)}>
        {formatPercent(data.benchmark_return_pct)}
      </span>
    );
  const excessReturn =
    data.excess_return_pct === null ? (
      'Not yet available'
    ) : (
      <span className={pnlClass(data.excess_return_pct)}>
        {formatPercent(data.excess_return_pct)}
      </span>
    );
  const excessHint =
    data.excess_return === null ? (
      `vs ${benchmarkName}`
    ) : (
      <>
        <PnlValue value={data.excess_return} /> vs {benchmarkName}
      </>
    );

  // Max drawdown arrives as a non-negative magnitude; show an explicit minus and
  // red when non-zero so it reads as a decline rather than a gain (neutral at 0).
  const maxDrawdown =
    data.max_drawdown === null ? (
      'Not yet available'
    ) : data.max_drawdown === 0 ? (
      '0.00%'
    ) : (
      <span className="text-red-700">−{formatPercent(data.max_drawdown)}</span>
    );
  const winRate =
    data.win_rate === null ? 'Not yet available' : formatPercent(data.win_rate);
  const dailyAvgOrders =
    data.daily_avg_orders === null
      ? 'Not yet available'
      : data.daily_avg_orders.toFixed(2);
  const aiCost =
    data.ai_cost_usd === null ? '—' : formatCurrency(data.ai_cost_usd);

  return (
    <div className="flex flex-col gap-6">
      <section role="group" aria-labelledby="kpi-performance">
        <div className="mb-3 flex items-center gap-2">
          <h3
            id="kpi-performance"
            className="text-sm font-semibold uppercase tracking-wide text-slate-500"
          >
            Performance
          </h3>
          <FreshnessBadge kind="live" />
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-6">
          <KpiTile label="Current value" value={formatCurrency(data.current_value)} />
          <KpiTile
            label="Unallocated cash"
            value={formatCurrency(data.unallocated_cash)}
            hint="Uninvested cash in the session"
          />
          <KpiTile
            label="Realised P&L"
            value={<PnlValue value={data.realised_pnl} />}
          />
          <KpiTile
            label="Unrealised P&L"
            value={<PnlValue value={data.unrealised_pnl} />}
          />
          <KpiTile
            label="Transaction fees"
            value={formatCurrency(data.total_fees)}
            hint="0.25% on crypto notional; equities free"
          />
          <KpiTile
            label="Daily avg. orders"
            value={dailyAvgOrders}
            hint={
              data.daily_avg_orders === null
                ? 'Needs a snapshot day'
                : 'Orders per snapshot day'
            }
          />
          <KpiTile
            label="Total return"
            value={
              <span className={pnlClass(data.total_return_pct)}>
                {formatPercent(data.total_return_pct)}
              </span>
            }
            hint={<PnlValue value={data.total_return} />}
          />
          <KpiTile
            label="Sharpe ratio"
            value={sharpe}
            hint={
              data.sharpe_ratio === null
                ? 'Needs more daily history'
                : 'Annualised, from daily NAV'
            }
          />
          <KpiTile
            label="Benchmark return"
            value={benchmarkReturn}
            hint={`${benchmarkName}, buy & hold`}
          />
          <KpiTile label="Excess return" value={excessReturn} hint={excessHint} />
          {!isRules && (
            <KpiTile
              label="AI cost"
              value={aiCost}
              hint={
                data.ai_cost_usd === null
                  ? 'Cost tracking unavailable'
                  : 'Cumulative LLM cost this session'
              }
            />
          )}
        </div>
      </section>

      <section role="group" aria-labelledby="kpi-risk">
        <h3
          id="kpi-risk"
          className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500"
        >
          Risk & trade quality
        </h3>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <KpiTile
            label="Maximum drawdown"
            value={maxDrawdown}
            hint={
              data.max_drawdown === null
                ? 'Needs a value snapshot'
                : 'Peak-to-trough, daily NAV'
            }
          />
          <KpiTile
            label="Win rate"
            value={winRate}
            hint={
              data.win_rate === null ? 'No closed positions yet' : 'of closed positions'
            }
          />
          <KpiTile
            label="Average win"
            value={
              data.average_win === null ? (
                'Not yet available'
              ) : (
                <PnlValue value={data.average_win} />
              )
            }
            hint={
              data.average_win === null
                ? 'No winning positions yet'
                : 'per winning position'
            }
          />
          <KpiTile
            label="Average loss"
            value={
              data.average_loss === null ? (
                'Not yet available'
              ) : (
                <PnlValue value={data.average_loss} />
              )
            }
            hint={
              data.average_loss === null
                ? 'No losing positions yet'
                : 'per losing position'
            }
          />
          <KpiTile
            label="Best trade"
            value={
              data.best_trade === null ? (
                'Not yet available'
              ) : (
                <PnlValue value={data.best_trade} />
              )
            }
            hint={
              data.best_trade === null ? 'No closed positions yet' : 'Largest realised gain'
            }
          />
          <KpiTile
            label="Worst trade"
            value={
              data.worst_trade === null ? (
                'Not yet available'
              ) : (
                <PnlValue value={data.worst_trade} />
              )
            }
            hint={
              data.worst_trade === null
                ? 'No closed positions yet'
                : 'Largest realised loss'
            }
          />
        </div>
      </section>
    </div>
  );
}

/**
 * The session's AI model. Owners of a non-archived session get a picker over the
 * catalog (retired models listed but not selectable) and a confirm button that
 * appears once a different model is chosen; everyone else sees the model name.
 */
function ModelSwitcher({
  sessionId,
  current,
  catalog,
  canAct,
}: {
  sessionId: string;
  current: string;
  catalog: ModelCatalogEntry[];
  canAct: boolean;
}) {
  const mutation = useChangeSessionModel(sessionId);
  if (!canAct) {
    return (
      <>
        <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
          Model
        </dt>
        <dd className="text-sm text-slate-900">{modelDisplayName(current, catalog)}</dd>
      </>
    );
  }
  return <ModelPicker current={current} catalog={catalog} mutation={mutation} />;
}

/**
 * A dropdown to switch the session's benchmark. Preselects the current benchmark,
 * lists the fixed catalog, shows in-flight/error state, and refreshes the session's
 * benchmark figures on success (the mutation invalidates the session, KPIs, and
 * value-history queries).
 */
function BenchmarkSwitcher({
  sessionId,
  canAct,
  current,
}: {
  sessionId: string;
  /** Trader role and ownership: may change the setting. */
  canAct: boolean;
  current: string;
}) {
  const { data: benchmarks } = useBenchmarks();
  const mutation = useChangeSessionBenchmark(sessionId);
  const catalog = Array.isArray(benchmarks) ? benchmarks : null;
  return (
    <div>
      <label
        htmlFor="benchmark-select"
        className="text-xs font-semibold uppercase tracking-wide text-slate-500"
      >
        Benchmark
      </label>
      <select
        id="benchmark-select"
        className="mt-1 block w-full rounded border border-slate-300 bg-white px-2 py-1 text-sm text-slate-900 disabled:opacity-60"
        value={current}
        disabled={mutation.isPending || !catalog || !canAct}
        onChange={(e) => mutation.mutate(e.target.value)}
      >
        {(catalog ?? [{ id: current, name: current }]).map((b) => (
          <option key={b.id} value={b.id}>
            {b.name}
          </option>
        ))}
      </select>
      {mutation.isPending && (
        <p role="status" aria-live="polite" className="mt-1 text-xs text-slate-500">
          Updating…
        </p>
      )}
      {mutation.isError && (
        <p role="alert" className="mt-1 text-xs text-red-700">
          Could not change the benchmark.
        </p>
      )}
    </div>
  );
}

/**
 * A dropdown to change the session's asset scope. Preselects the current scope and
 * shows in-flight/error state. When the selected scope would liquidate currently
 * held positions — a narrowing that excludes a held position's asset class — it
 * shows a confirmation warning and only requests the change after the user
 * confirms; declining leaves the control on the current scope and requests
 * nothing. A non-liquidating change (a widening, or a narrowing that excludes
 * nothing held) requests immediately. Held classes are derived from the session's
 * by-category performance; if that has not loaded, any narrowing warns.
 */
function ScopeSwitcher({
  sessionId,
  canAct,
  current,
}: {
  sessionId: string;
  /** Trader role and ownership: may change the setting. */
  canAct: boolean;
  current: string;
}) {
  const mutation = useChangeSessionScope(sessionId);
  const { data: sectorPerformance } = useSessionSectorPerformance(sessionId);
  const [pending, setPending] = useState<'stocks' | 'crypto' | 'both' | null>(
    null,
  );

  const held = heldAssetClasses(sectorPerformance);

  /** Whether switching to `next` would liquidate a currently-held position. */
  function wouldLiquidate(next: string): boolean {
    const allowed = scopeAllows(next);
    if (held === null) {
      // Attribution not loaded: warn whenever the change drops an allowed class.
      return scopeAllows(current).some((c) => !allowed.includes(c));
    }
    return held.some((c) => !allowed.includes(c));
  }

  function handleSelect(next: 'stocks' | 'crypto' | 'both') {
    if (next === current) return;
    if (wouldLiquidate(next)) {
      setPending(next);
      return;
    }
    mutation.mutate(next);
  }

  return (
    <div>
      <label
        htmlFor="scope-select"
        className="text-xs font-semibold uppercase tracking-wide text-slate-500"
      >
        Change scope
      </label>
      <select
        id="scope-select"
        className="mt-1 block w-full rounded border border-slate-300 bg-white px-2 py-1 text-sm text-slate-900 disabled:opacity-60"
        value={current}
        disabled={mutation.isPending || !canAct}
        onChange={(e) =>
          handleSelect(e.target.value as 'stocks' | 'crypto' | 'both')
        }
      >
        {SCOPE_OPTIONS.map((o) => (
          <option key={o.value} value={o.value}>
            {o.label}
          </option>
        ))}
      </select>
      {pending && (
        <div
          role="alertdialog"
          aria-label="Confirm scope change"
          className="mt-2 rounded border border-amber-300 bg-amber-50 p-2 text-xs text-amber-900"
        >
          <p>
            Changing to “{SCOPE_LABELS[pending]}” will sell all out-of-scope
            holdings. This cannot be undone.
          </p>
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              className="rounded bg-amber-600 px-2 py-1 font-medium text-white hover:bg-amber-700"
              onClick={() => {
                mutation.mutate(pending);
                setPending(null);
              }}
            >
              Sell &amp; change
            </button>
            <button
              type="button"
              className="rounded border border-slate-300 bg-white px-2 py-1 font-medium text-slate-700 hover:bg-slate-50"
              onClick={() => setPending(null)}
            >
              Cancel
            </button>
          </div>
        </div>
      )}
      {mutation.isPending && (
        <p role="status" aria-live="polite" className="mt-1 text-xs text-slate-500">
          Updating…
        </p>
      )}
      {mutation.isError && (
        <p role="alert" className="mt-1 text-xs text-red-700">
          Could not change the scope.
        </p>
      )}
    </div>
  );
}

/**
 * An "Add capital" control: a numeric amount input plus a submit button that
 * increases the session's capital (increase-only). Empty, non-numeric, zero, and
 * negative amounts are rejected client-side without a request; a successful
 * submit clears the field and the hook invalidates the session, its KPIs, and its
 * value-history so the added investable cash is reflected.
 */
function CapitalIncreaser({ sessionId, canAct }: { sessionId: string; canAct: boolean }) {
  const [amount, setAmount] = useState('');
  const mutation = useIncreaseSessionCapital(sessionId);
  const parsed = Number(amount);
  const valid = amount.trim() !== '' && Number.isFinite(parsed) && parsed > 0;

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!valid || mutation.isPending) return;
    mutation.mutate(parsed, { onSuccess: () => setAmount('') });
  }

  if (!canAct) return null;
  return (
    <form onSubmit={handleSubmit}>
      <label
        htmlFor="capital-amount"
        className="text-xs font-semibold uppercase tracking-wide text-slate-500"
      >
        Add capital
      </label>
      <div className="mt-1 flex gap-2">
        <input
          id="capital-amount"
          type="number"
          min="0"
          step="any"
          inputMode="decimal"
          placeholder="Amount"
          className="block w-full rounded border border-slate-300 bg-white px-2 py-1 text-sm text-slate-900 disabled:opacity-60"
          value={amount}
          disabled={mutation.isPending}
          onChange={(e) => setAmount(e.target.value)}
        />
        <button
          type="submit"
          className="rounded bg-slate-900 px-2 py-1 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-60"
          disabled={!valid || mutation.isPending}
        >
          Add
        </button>
      </div>
      {mutation.isPending && (
        <p role="status" aria-live="polite" className="mt-1 text-xs text-slate-500">
          Adding…
        </p>
      )}
      {mutation.isError && (
        <p role="alert" className="mt-1 text-xs text-red-700">
          Could not add capital.
        </p>
      )}
    </form>
  );
}

/** The session's churn-control rules, with an inline editor for those who may act. */
function ChurnControlSetting({
  session,
  canAct,
}: {
  session: PaperTradingSession;
  canAct: boolean;
}) {
  const [editing, setEditing] = useState(false);
  return (
    <>
      <dt className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
        Churn control
        {canAct && !editing && (
          <button
            type="button"
            className="text-xs font-medium normal-case tracking-normal text-slate-700 underline hover:text-slate-900"
            onClick={() => setEditing(true)}
          >
            Edit
          </button>
        )}
      </dt>
      <dd className="text-sm text-slate-900">
        {editing ? (
          <ChurnControlEditor session={session} onDone={() => setEditing(false)} />
        ) : session.churn_control_enabled ? (
          <ul className="space-y-0.5" data-testid="churn-control-rules">
            {churnRuleLines(session).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        ) : (
          'Off'
        )}
      </dd>
    </>
  );
}

/**
 * Inline editor for the churn-control opt-in and its three rules, pre-filled from
 * the session. Invalid values block saving; closes on a successful save.
 */
function ChurnControlEditor({
  session,
  onDone,
}: {
  session: PaperTradingSession;
  onDone: () => void;
}) {
  const [enabled, setEnabled] = useState(session.churn_control_enabled);
  const [draft, setDraft] = useState<ChurnDraft>(() => churnDraftFromSession(session));
  const mutation = useChangeSessionChurnControl(session.id);
  const errors = churnDraftErrors(draft);
  const values = churnDraftToValues(draft);
  const canSave = !mutation.isPending && (!enabled || values !== null);

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (!canSave) return;
    const stored = {
      min_trade_usd: session.churn_min_trade_usd,
      drift_band_pct: session.churn_drift_band_pct,
      min_holding_days: session.churn_min_holding_days,
    };
    mutation.mutate({ enabled, ...(values ?? stored) }, { onSuccess: onDone });
  }

  const fields: {
    key: keyof ChurnDraft;
    id: string;
    label: string;
    max: number;
    step: string;
  }[] = [
    {
      key: 'minTradeUsd',
      id: 'churn-edit-min-trade',
      label: 'Minimum trade ($)',
      max: MAX_CHURN_MIN_TRADE_USD,
      step: 'any',
    },
    {
      key: 'driftBandPoints',
      id: 'churn-edit-drift-band',
      label: 'Drift band (points)',
      max: MAX_CHURN_DRIFT_BAND_POINTS,
      step: '0.5',
    },
    {
      key: 'minHoldingDays',
      id: 'churn-edit-min-holding',
      label: 'Minimum holding period (days)',
      max: MAX_CHURN_MIN_HOLDING_DAYS,
      step: '1',
    },
  ];

  return (
    <form onSubmit={handleSubmit} className="mt-1 space-y-2">
      <label className="flex items-center gap-2 text-sm text-slate-900">
        <input
          type="checkbox"
          checked={enabled}
          disabled={mutation.isPending}
          onChange={(e) => setEnabled(e.target.checked)}
        />
        Reduce churn
      </label>
      {enabled &&
        fields.map((field) => (
          <div key={field.id}>
            <label htmlFor={field.id} className="block text-xs text-slate-600">
              {field.label}
            </label>
            <input
              id={field.id}
              type="number"
              min="0"
              max={field.max}
              step={field.step}
              inputMode="decimal"
              aria-invalid={errors[field.key]}
              className="mt-0.5 block w-full rounded border border-slate-300 bg-white px-2 py-1 text-sm text-slate-900 disabled:opacity-60 aria-[invalid=true]:border-red-500"
              value={draft[field.key]}
              disabled={mutation.isPending}
              onChange={(e) => setDraft({ ...draft, [field.key]: e.target.value })}
            />
          </div>
        ))}
      <p className="text-xs text-slate-500">
        Changes apply from the next rebalance. Set a rule to 0 to turn it off.
      </p>
      <div className="flex gap-2">
        <button
          type="submit"
          className="rounded bg-slate-900 px-2 py-1 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-60"
          disabled={!canSave}
        >
          Save
        </button>
        <button
          type="button"
          className="rounded border border-slate-300 px-2 py-1 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          disabled={mutation.isPending}
          onClick={onDone}
        >
          Cancel
        </button>
      </div>
      {mutation.isPending && (
        <p role="status" aria-live="polite" className="text-xs text-slate-500">
          Saving…
        </p>
      )}
      {mutation.isError && (
        <p role="alert" className="text-xs text-red-700">
          Could not update churn control.
        </p>
      )}
    </form>
  );
}

/** Turn a raw source/risk slug into a display label. */
function humanizeSlug(value: string | null | undefined): string {
  if (!value) return '—';
  return value.replace(/[-_]/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

function PortfolioFact({ label, value }: { label: string; value: string }) {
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
 * Folded-in portfolio definition for the session detail view. Resolves the
 * session's portfolio by its `portfolio_id` and renders the portfolio's
 * overview facts plus a list of the session's open positions. Fail-soft: when the portfolio cannot be
 * resolved (no id, still loading, 404, or a non-portfolio shape), it renders
 * nothing so the rest of the session content still shows.
 */
function PortfolioDefinition({ session }: { session: PaperTradingSession | undefined }) {
  const { data: portfolio } = usePortfolio(session?.portfolio_id ?? '');
  if (!session || !portfolio || !Array.isArray(portfolio.stocks)) return null;
  return (
    <>
      <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">
          Portfolio overview
        </h2>
        <dl className="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <PortfolioFact label="Source" value={humanizeSlug(portfolio.source)} />
          {portfolio.source !== 'rules_based' && (
            <PortfolioFact
              label="Risk profile"
              value={humanizeSlug(portfolio.risk_profile)}
            />
          )}
          <PortfolioFact
            label="Max allocation"
            value={`${(portfolio.max_allocation_pct * 100).toFixed(0)}%`}
          />
          <PortfolioFact label="Holdings" value={String(session.holdings.length)} />
          <PortfolioFact
            label="Created"
            value={new Date(portfolio.created_at).toLocaleString()}
          />
          <PortfolioFact
            label="Source run"
            value={portfolio.source_run_id ?? '—'}
          />
        </dl>
      </div>

      <div className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <h2 className="text-lg font-semibold text-slate-900">Holdings</h2>
        {session.holdings.length === 0 ? (
          <p className="mt-3 text-sm text-slate-400">No holdings.</p>
        ) : (
          <ul className="mt-4 flex flex-wrap gap-2">
            {session.holdings.map((ticker) => (
              <li key={ticker}>
                <Link
                  to={`/assets/${ticker}`}
                  className="inline-flex items-center rounded-full bg-slate-100 px-3 py-1 text-sm font-medium text-slate-700 hover:bg-slate-200"
                >
                  {ticker}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </>
  );
}

export function PaperTradingSessionPage() {
  const { id = '' } = useParams<{ id: string }>();
  // The list endpoint is the source of session summary data; find this session.
  // Include archived rows so an archived session can still be viewed/unarchived.
  const { data: sessionsData } = useSessions({
    ...DEFAULT_SESSIONS_PARAMS,
    includeArchived: true,
  });
  const session = sessionsData?.items.find((s) => s.id === id);
  const isRules = session !== undefined && isRulesBased(session.strategy_key);
  // Reconcile broker order statuses on mount and poll until all fills settle;
  // the hook invalidates the trades/positions/chart queries as statuses change.
  useSessionOrderSync(id);
  const canTrade = useHasRole('trader');
  const isOwn = useIsOwn(session?.owner_user_id);

  return (
    <section className="flex flex-col gap-6">
      <BackLink />
      <SessionHeader session={session} sessionId={id} />
      {session && <SavingsPlanCard session={session} canAct={canTrade && isOwn} />}
      <KpiRow sessionId={id} isRules={isRules} />
      <SessionValueChart sessionId={id} />
      <SessionSectorPerformanceCard sessionId={id} />
      <PortfolioDefinition session={session} />
      <EventsPanel sessionId={id} isRules={isRules} />
      <TradesPanel sessionId={id} />
      <OrdersPanel owner="ai_session" ownerId={id} />
      <PositionsPanel sessionId={id} />
      <RunsPanel sessionId={id} />
    </section>
  );
}

export default PaperTradingSessionPage;
