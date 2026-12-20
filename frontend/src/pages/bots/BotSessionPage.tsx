import { useState, type ComponentProps, type ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  BOT_DECISIONS_PAGE_SIZE,
  BOT_TRADES_PAGE_SIZE,
  useBotDecisions,
  useBotSession,
  useBotKpis,
  useBotSummary,
  useBotTrades,
  usePresets,
  useStopBotSession,
  useStrategies,
  useArchiveBotSession,
} from '../../api/bots';
import { useBenchmarks } from '../../api/paperTrading';
import { BotValueChart } from './BotValueChart';
import { OrdersPanel } from '../../components/orders/OrdersPanel';
import { StatTile } from '../../components/dashboard/StatTile';
import { Panel } from '../paper-trading/PaperTradingSessionPage';
import {
  formatCurrency,
  formatPercent,
  formatQuantity,
  formatRelativeTime,
} from '../../lib/format';
import type {
  BotDecisionOutcome,
  BotKpis,
  BotTickDecision,
  BotSession,
  SessionSummaryStats,
  TradeExtreme,
  BotTrade,
} from '../../types/api';
import { useHasRole } from '../../auth/useRoles';
import { useIsOwn } from '../../api/me';
import { ownerLabel } from '../../components/AllUsersToggle';

/** Status pill colors per bot status. */
const STATUS_STYLES: Record<string, string> = {
  active: 'bg-emerald-100 text-emerald-800',
  stopped: 'bg-slate-100 text-slate-700',
  archived: 'bg-slate-100 text-slate-500',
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

/** Format an ISO timestamp for display, or an em dash when absent. */
function ts(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleString() : '—';
}

/**
 * Describe the freshness basis of the live-value figure: an intraday value point
 * reads "as of HH:MM"; a daily snapshot reads "end-of-day basis"; before any
 * observation the figure is marked at cost.
 */
function liveValueHint(kpis: BotKpis): string {
  if (kpis.value_as_of === null) return 'Marked at cost';
  if (!kpis.value_is_intraday) return 'End-of-day basis';
  const time = new Date(kpis.value_as_of).toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  });
  return `Intraday, as of ${time}`;
}

/**
 * Freshness of an observation-derived figure (live value, total return, unrealised
 * P&L): `live` when the current value came from an intraday value point, else `eod`.
 */
function valueFreshness(kpis: BotKpis): 'live' | 'eod' {
  return kpis.value_is_intraday ? 'live' : 'eod';
}

/**
 * A per-tile freshness badge: `live` (emerald) marks a marked-to-market figure that
 * updates through the trading day; `eod` (grey) marks a figure derived from the latest
 * daily snapshot. Shown on every performance tile so each figure's basis is explicit.
 */
function TileFreshnessBadge({ kind }: { kind: 'live' | 'eod' }) {
  const live = kind === 'live';
  return (
    <span
      data-testid={`tile-freshness-${kind}`}
      title={
        live
          ? 'Live: marked to market from the most recent intraday value, so it updates through the trading day.'
          : 'End of day: derived from the latest daily snapshot, so it updates once per day after the close.'
      }
      className={`inline-flex shrink-0 items-center rounded-full px-1.5 py-0.5 text-[0.6rem] font-medium ${
        live ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-600'
      }`}
    >
      {live ? 'Live' : 'EOD'}
    </span>
  );
}

/** Colour a P&L value green/red/neutral. */
function pnlClass(value: number): string {
  if (value > 0) return 'text-emerald-700';
  if (value < 0) return 'text-red-700';
  return 'text-slate-700';
}

/** A P&L figure coloured green/red/neutral by sign. */
function PnlValue({ value }: { value: number }) {
  return <span className={pnlClass(value)}>{formatCurrency(value)}</span>;
}

/** Compact summary of a bot's traded symbol set. */
function symbolsSummary(bot: BotSession): string {
  const tickers = bot.symbols.map((s) => s.ticker);
  if (tickers.length === 0) return '—';
  if (tickers.length <= 3) return tickers.join(', ');
  return `${tickers[0]} +${tickers.length - 1}`;
}


/** Render a strategy-param object as a compact `key: value` list. */
function paramsSummary(params: Record<string, unknown>): string {
  const entries = Object.entries(params);
  if (entries.length === 0) return '—';
  return entries.map(([k, v]) => `${k}: ${String(v)}`).join(', ');
}

/** Orchestrator-deployed bots return to their orchestrator; manual bots to the list. */
function BackLink({ sessionId }: { sessionId: string }) {
  const { data: bot } = useBotSession(sessionId);
  const orchestratorId = bot?.orchestrator_id ?? null;
  return (
    <Link
      to={orchestratorId ? `/orchestrators/${orchestratorId}` : '/bots'}
      className="inline-flex items-center gap-1 text-sm font-medium text-emerald-700 hover:text-emerald-800 hover:underline"
    >
      <span aria-hidden="true">←</span>{' '}
      {orchestratorId
        ? `Back to ${bot?.orchestrator_label ?? 'orchestrator'}`
        : 'Back to bots'}
    </Link>
  );
}

/** Red banner while the bot's recent ticks have failed (cleared by a successful tick). */
function FailureBanner({ sessionId }: { sessionId: string }) {
  const { data: bot } = useBotSession(sessionId);
  const failures = bot?.consecutive_failures ?? 0;
  if (!bot || failures <= 0) return null;
  return (
    <div
      role="alert"
      data-testid="bot-failure-banner"
      className="rounded-lg border border-red-300 bg-red-50 p-4 text-red-800"
    >
      <p className="font-semibold">
        {failures === 1
          ? 'The last tick failed for this bot'
          : `The last ${failures} ticks failed for this bot`}
        {bot.last_failure_at && (
          <span className="font-normal">
            {' '}
            · latest {new Date(bot.last_failure_at).toLocaleString()}
          </span>
        )}
      </p>
      {bot.last_failure_error && (
        <p className="mt-1 text-sm">{bot.last_failure_error}</p>
      )}
    </div>
  );
}

// Bot KPI tiles are always rendered at the compact density.
function KpiTile(props: Omit<ComponentProps<typeof StatTile>, 'size'>) {
  return <StatTile size="compact" {...props} />;
}

/** A best/worst closed round-trip tile: realized P&L with the ticker as hint. */
function TradeExtremeTile({
  label,
  trade,
  badge,
}: {
  label: string;
  trade: TradeExtreme | null;
  badge?: ReactNode;
}) {
  if (trade === null) {
    return (
      <KpiTile label={label} value="—" hint="No closed trades yet" badge={badge} />
    );
  }
  return (
    <KpiTile
      label={label}
      value={<PnlValue value={trade.realised_pnl} />}
      hint={trade.ticker}
      badge={badge}
    />
  );
}

/**
 * A benchmark-comparison tile: the session's excess return as the primary figure
 * and the benchmark's own buy-and-hold return as the hint, headed "vs {name}".
 * Renders an em-dash when the comparison is unavailable (no snapshot yet / no closes).
 */
function BenchmarkTile({
  benchmark,
  benchmarkReturnPct,
  excessReturnPct,
  badge,
}: {
  benchmark: string;
  benchmarkReturnPct: number | null;
  excessReturnPct: number | null;
  badge?: ReactNode;
}) {
  const { data: benchmarks } = useBenchmarks();
  const catalog = Array.isArray(benchmarks) ? benchmarks : [];
  const name = catalog.find((b) => b.id === benchmark)?.name ?? benchmark;

  if (benchmarkReturnPct === null || excessReturnPct === null) {
    return (
      <KpiTile
        label={`vs ${name}`}
        value="—"
        hint="Needs a daily snapshot"
        badge={badge}
      />
    );
  }
  return (
    <KpiTile
      label={`vs ${name}`}
      value={
        <span className={pnlClass(excessReturnPct)}>
          {formatPercent(excessReturnPct)}
        </span>
      }
      hint={`Benchmark ${formatPercent(benchmarkReturnPct)}, buy & hold`}
      badge={badge}
    />
  );
}

function Fact({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wide text-slate-500">
        {label}
      </dt>
      <dd className="text-sm text-slate-900">{value}</dd>
    </div>
  );
}

/**
 * Where a session's configuration came from: its preset's display name (marked
 * "customized" when changed from it), or "Custom configuration" without a preset.
 * Falls back to the raw key when the preset is no longer in the catalog.
 */
function PresetProvenance({
  presetKey,
  customized,
}: {
  presetKey: string | null;
  customized: boolean;
}) {
  const { data: presets } = usePresets();
  if (presetKey === null) return <span>Custom configuration</span>;
  const preset = Array.isArray(presets)
    ? presets.find((p) => p.key === presetKey)
    : undefined;
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <span>{preset?.display_name ?? presetKey}</span>
      {customized && (
        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium text-amber-800">
          Customized
        </span>
      )}
    </span>
  );
}

function SessionHeader({ sessionId }: { sessionId: string }) {
  const { data: bot } = useBotSession(sessionId);
  const { data: strategies } = useStrategies();
  const stop = useStopBotSession();
  const archive = useArchiveBotSession();
  const canTrade = useHasRole('trader');
  // Actions need the trader role and ownership (admins only view others' bots).
  const isOwn = useIsOwn(bot?.owner_user_id);

  const actions = bot && canTrade && isOwn ? (
    <div className="flex flex-wrap items-center gap-2">
      {bot.status === 'active' && (
        <button
          type="button"
          onClick={() => stop.mutate(sessionId)}
          disabled={stop.isPending}
          className="rounded border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          {stop.isPending ? 'Stopping…' : 'Stop'}
        </button>
      )}
      {bot.status === 'stopped' && (
        <button
          type="button"
          onClick={() => archive.mutate(sessionId)}
          disabled={archive.isPending}
          className="rounded border border-slate-300 px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          {archive.isPending ? 'Archiving…' : 'Archive'}
        </button>
      )}
    </div>
  ) : null;

  const feedback =
    stop.isError || archive.isError ? (
      <p role="alert" className="mt-4 text-sm text-red-700">
        {stop.isError ? 'Could not stop the bot.' : 'Could not archive the bot.'}
      </p>
    ) : null;

  if (!bot) {
    return (
      <header className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Bot</h1>
      </header>
    );
  }

  return (
    <header className="rounded-lg border border-slate-200 bg-white p-6 shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-slate-900">
              {bot.display_name}
            </h1>
            <p className="text-sm text-slate-500">
              {(Array.isArray(strategies)
                ? strategies.find((s) => s.key === bot.strategy_key)?.display_name
                : undefined) ?? bot.strategy_key}
            </p>
          </div>
          <StatusBadge status={bot.status} />
          {!isOwn && (
            <span className="text-sm text-slate-500" data-testid="bot-owner">
              Owner: {ownerLabel(bot.owner)}
            </span>
          )}
          {bot.archived_at != null && (
            <span className="inline-flex items-center rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-500">
              Archived
            </span>
          )}
        </div>
        {actions}
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-4">
        <Fact
          label="Symbols"
          value={
            <span title={bot.symbols.map((s) => s.ticker).join(', ')}>
              {bot.symbols.length} ({symbolsSummary(bot)})
            </span>
          }
        />
        <Fact label="Capital" value={formatCurrency(bot.allocated_capital)} />
        <Fact label="Benchmark" value={bot.benchmark} />
        <Fact
          label="Preset"
          value={
            <PresetProvenance
              presetKey={bot.preset_key}
              customized={bot.preset_customized}
            />
          }
        />
        {bot.orchestrator_id !== null && (
          <Fact
            label="Deployed by"
            value={
              <Link
                to={`/orchestrators/${bot.orchestrator_id}`}
                className="text-emerald-700 hover:underline"
              >
                {bot.orchestrator_label ?? 'Orchestrator'}
              </Link>
            }
          />
        )}
        <Fact label="Parameters" value={paramsSummary(bot.strategy_params)} />
        <Fact
          label="Sizing"
          value={
            bot.sizing_method === 'atr_risk'
              ? `ATR risk ${(bot.risk_pct * 100).toFixed(1)}% · k=${bot.atr_k}`
              : 'All-in'
          }
        />
        <Fact
          label="Max per-name"
          value={`${(bot.max_position_pct * 100).toFixed(0)}%`}
        />
        <Fact label="Max positions" value={String(bot.max_positions)} />
        <Fact
          label="Take-profit"
          value={
            bot.take_profit_pct == null
              ? 'Off'
              : `${+(bot.take_profit_pct * 100).toFixed(2)}% above entry`
          }
        />
        <Fact
          label="Stop-loss"
          value={
            bot.stop_loss_pct == null
              ? 'Off'
              : `${+(bot.stop_loss_pct * 100).toFixed(2)}% below entry`
          }
        />
        <Fact
          label="Drawdown stop"
          value={`${(bot.drawdown_stop_pct * 100).toFixed(0)}% from peak`}
        />
        <Fact
          label="Cash buffer"
          value={`${(bot.cash_buffer_pct * 100).toFixed(0)}%`}
        />
        <Fact label="Open positions" value={String(bot.positions.length)} />
        <Fact label="Last tick" value={ts(bot.last_tick_at)} />
        <Fact label="Created" value={ts(bot.created_at)} />
      </dl>
      {feedback}
    </header>
  );
}

function KpiRow({ sessionId }: { sessionId: string }) {
  const { data, isPending, isError } = useBotKpis(sessionId);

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

  const maxDrawdown =
    data.max_drawdown === 0 ? (
      '0.00%'
    ) : (
      <span className="text-red-700">−{formatPercent(data.max_drawdown)}</span>
    );

  const sharpe =
    data.sharpe_ratio === null
      ? 'Not yet available'
      : data.sharpe_ratio.toFixed(2);

  return (
    <section role="group" aria-labelledby="bot-kpi-performance">
      <h3
        id="bot-kpi-performance"
        className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500"
      >
        Performance
      </h3>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <KpiTile
          label="Live value"
          value={formatCurrency(data.current_value)}
          hint={liveValueHint(data)}
          badge={<TileFreshnessBadge kind={valueFreshness(data)} />}
        />
        <KpiTile
          label="End of day value"
          value={
            data.eod_value === null ? '—' : formatCurrency(data.eod_value)
          }
          hint={
            data.eod_value === null
              ? 'Needs a daily snapshot'
              : 'Last daily snapshot'
          }
          badge={<TileFreshnessBadge kind="eod" />}
        />
        <KpiTile
          label="Available cash"
          value={formatCurrency(data.cash)}
          hint="Free cash not deployed in open positions"
          badge={<TileFreshnessBadge kind="live" />}
        />
        <KpiTile
          label="Total return"
          value={
            <span className={pnlClass(data.total_return_pct)}>
              {formatPercent(data.total_return_pct)}
            </span>
          }
          hint={<PnlValue value={data.total_return} />}
          badge={<TileFreshnessBadge kind={valueFreshness(data)} />}
        />
        <KpiTile
          label="Maximum drawdown"
          value={maxDrawdown}
          hint="Peak-to-trough, daily NAV"
          badge={<TileFreshnessBadge kind="eod" />}
        />
        <KpiTile
          label="Sharpe ratio"
          value={sharpe}
          hint={
            data.sharpe_ratio === null
              ? 'Needs more daily history'
              : 'Annualised, from daily NAV'
          }
          badge={<TileFreshnessBadge kind="eod" />}
        />
        <KpiTile
          label="Realised P&L"
          value={<PnlValue value={data.realised_pnl} />}
          badge={<TileFreshnessBadge kind="live" />}
        />
        <KpiTile
          label="Unrealised P&L"
          value={<PnlValue value={data.unrealised_pnl} />}
          badge={<TileFreshnessBadge kind={valueFreshness(data)} />}
        />
        <TradeExtremeTile
          label="Best trade"
          trade={data.best_trade}
          badge={<TileFreshnessBadge kind="live" />}
        />
        <TradeExtremeTile
          label="Worst trade"
          trade={data.worst_trade}
          badge={<TileFreshnessBadge kind="live" />}
        />
        <BenchmarkTile
          benchmark={data.benchmark}
          benchmarkReturnPct={data.benchmark_return_pct}
          excessReturnPct={data.excess_return_pct}
          badge={<TileFreshnessBadge kind="eod" />}
        />
        <KpiTile
          label="Total trades"
          value={String(data.total_trades)}
          badge={<TileFreshnessBadge kind="live" />}
        />
      </div>
    </section>
  );
}

/** How the open-positions table is ordered. */
type PositionSort = 'ticker' | 'opened';

function PositionsPanel({ sessionId }: { sessionId: string }) {
  const {
    data: bot,
    isPending,
    isError,
    error,
    refetch,
  } = useBotSession(sessionId);
  const [sort, setSort] = useState<PositionSort>('ticker');
  const positions = bot?.positions ?? [];
  // Default: ascending ticker (matching the deterministic tick entry order);
  // alternatively by the time each position was opened, oldest first.
  const sorted = [...positions].sort((a, b) =>
    sort === 'opened'
      ? a.opened_at.localeCompare(b.opened_at)
      : a.ticker.localeCompare(b.ticker),
  );
  const sortControl = (
    <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
      Sort by
      <select
        value={sort}
        onChange={(event) => setSort(event.target.value as PositionSort)}
        className="rounded border border-slate-300 bg-white px-2 py-1 text-sm text-slate-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500"
      >
        <option value="ticker">Ticker</option>
        <option value="opened">Opened</option>
      </select>
    </label>
  );
  return (
    <Panel
      title="Open positions"
      count={positions.length}
      isPending={isPending}
      isError={isError}
      error={error}
      onRetry={() => void refetch()}
      isEmpty={positions.length === 0}
      emptyText="No open positions — the bot is holding cash."
      actions={sortControl}
    >
      <table className="w-full min-w-[520px] border-collapse text-sm">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
            <th className="px-4 py-3">Ticker</th>
            <th className="px-4 py-3 text-right">Quantity</th>
            <th className="px-4 py-3 text-right">Avg price</th>
            <th className="px-4 py-3 text-right">Cost basis</th>
            <th className="px-4 py-3">Opened</th>
          </tr>
        </thead>
        <tbody>
          {sorted.map((p) => (
            <tr
              key={p.asset_id}
              className="border-b border-slate-100 hover:bg-slate-50"
            >
              <td className="px-4 py-3 font-semibold">
                <Link
                  to={`/assets/${p.ticker}`}
                  className="text-emerald-700 hover:underline"
                >
                  {p.ticker}
                </Link>
                {p.exit_blocked_at && (
                  <div className="mt-1 text-xs font-normal text-amber-800">
                    <span
                      data-testid="exit-blocked-badge"
                      className="rounded bg-amber-100 px-1.5 py-0.5 font-medium"
                      title={`Exit refused since ${ts(p.exit_blocked_at)}`}
                    >
                      Exit blocked
                    </span>{' '}
                    The account holds less than this position. Check the{' '}
                    <Link to="/account" className="underline">
                      Account page
                    </Link>
                    ; the bot retries once it is covered.
                  </div>
                )}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {formatQuantity(p.quantity)}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {formatCurrency(p.avg_price)}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {formatCurrency(p.quantity * p.avg_price)}
              </td>
              <td className="px-4 py-3 text-slate-500">{ts(p.opened_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}

function TradesPanel({ sessionId }: { sessionId: string }) {
  const [page, setPage] = useState(0);
  const { data, isPending, isError, error, refetch } = useBotTrades(sessionId, {
    offset: page * BOT_TRADES_PAGE_SIZE,
  });
  const trades = data?.items ?? [];
  const total = data?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / BOT_TRADES_PAGE_SIZE));
  const hasPrev = page > 0;
  const hasNext = (page + 1) * BOT_TRADES_PAGE_SIZE < total;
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
    >
      <table className="w-full min-w-[720px] border-collapse text-sm">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
            <th className="px-4 py-3">Ticker</th>
            <th className="px-4 py-3">Side</th>
            <th className="px-4 py-3 text-right">Qty</th>
            <th className="px-4 py-3 text-right">Price</th>
            <th className="px-4 py-3 text-right">Fees</th>
            <th className="px-4 py-3">Reason</th>
            <th className="px-4 py-3">Status</th>
            <th className="px-4 py-3">Executed</th>
          </tr>
        </thead>
        <tbody>
          {trades.map((t: BotTrade) => (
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
                {t.filled_price == null ? '—' : formatCurrency(t.filled_price)}
              </td>
              <td className="px-4 py-3 text-right tabular-nums text-slate-700">
                {formatCurrency(t.fees)}
              </td>
              <td className="px-4 py-3 text-slate-700">{t.reason ?? '—'}</td>
              <td className="px-4 py-3 text-slate-700">{t.status}</td>
              <td className="px-4 py-3 text-slate-500">{ts(t.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <nav
        aria-label="Trade ledger pagination"
        className="flex items-center justify-between gap-4 px-4 py-3 text-sm text-slate-600"
      >
        <button
          type="button"
          onClick={() => setPage((p) => Math.max(0, p - 1))}
          disabled={!hasPrev}
          className="rounded border border-slate-300 px-3 py-1 font-medium text-slate-700 enabled:hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Previous
        </button>
        <span className="tabular-nums">
          Page {page + 1} of {pageCount}
        </span>
        <button
          type="button"
          onClick={() => setPage((p) => p + 1)}
          disabled={!hasNext}
          className="rounded border border-slate-300 px-3 py-1 font-medium text-slate-700 enabled:hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Next
        </button>
      </nav>
    </Panel>
  );
}

const OUTCOME_LABELS: Record<BotDecisionOutcome, string> = {
  no_fresh_data: 'No fresh data',
  warming_up: 'Warming up',
  hold: 'Hold',
  entered: 'Entered',
  no_slot: 'No free slot',
  too_small: 'Too small',
  unresolved_order: 'Unresolved order',
  not_filled: 'Not filled',
  rejected: 'Rejected',
  take_profit: 'Take profit',
  stop_loss: 'Stop loss',
  strategy_exit: 'Strategy exit',
  exit_blocked: 'Exit blocked',
  drawdown_kill_switch: 'Drawdown kill-switch',
};

function outcomeLabel(outcome: string): string {
  return OUTCOME_LABELS[outcome as BotDecisionOutcome] ?? outcome;
}

/** Non-zero outcome counts, largest first (ties by label). */
function sortedCounts(
  counts: Partial<Record<BotDecisionOutcome, number>>,
): [BotDecisionOutcome, number][] {
  return (Object.entries(counts) as [BotDecisionOutcome, number][])
    .filter(([, n]) => n > 0)
    .sort(
      ([a, x], [b, y]) => y - x || outcomeLabel(a).localeCompare(outcomeLabel(b)),
    );
}

function TickRow({ tick }: { tick: BotTickDecision }) {
  const counts = sortedCounts(tick.outcome_counts);
  return (
    <li className="border-b border-slate-100 last:border-b-0">
      <details>
        <summary className="flex cursor-pointer flex-wrap items-baseline gap-x-3 gap-y-1 px-4 py-2 text-sm hover:bg-slate-50">
          <span className="tabular-nums text-slate-700">{ts(tick.ticked_at)}</span>
          {tick.skipped && <span className="text-xs text-amber-700">skipped</span>}
          <span className="text-xs text-slate-500">
            {counts.map(([o, n]) => `${outcomeLabel(o)} ${n}`).join(' · ')}
          </span>
        </summary>
        <ul className="space-y-1 px-8 pb-3 text-sm text-slate-700">
          {tick.decisions.map((d, i) => (
            <li key={`${d.phase}-${d.ticker}-${i}`}>
              <span className="font-semibold">{d.ticker || 'Bot'}</span>
              {' — '}
              <span>{outcomeLabel(d.outcome)}</span>
              {d.reason && <span className="text-slate-500"> — {d.reason}</span>}
            </li>
          ))}
        </ul>
      </details>
    </li>
  );
}

function RecentDecisionsPanel({ sessionId }: { sessionId: string }) {
  const [page, setPage] = useState(0);
  const { data, isPending, isError, error, refetch } = useBotDecisions(sessionId, {
    offset: page * BOT_DECISIONS_PAGE_SIZE,
  });
  const ticks = data?.items ?? [];
  const total = data?.total ?? 0;
  const totals = sortedCounts(data?.outcome_totals ?? {});
  const pageCount = Math.max(1, Math.ceil(total / BOT_DECISIONS_PAGE_SIZE));
  const hasPrev = page > 0;
  const hasNext = (page + 1) * BOT_DECISIONS_PAGE_SIZE < total;
  return (
    <Panel
      title="Recent decisions"
      count={data?.total}
      isPending={isPending}
      isError={isError}
      error={error}
      onRetry={() => void refetch()}
      isEmpty={total === 0}
      emptyText="No decisions recorded yet."
    >
      <ul
        aria-label="Decision totals"
        className="flex flex-wrap gap-2 border-b border-slate-200 px-4 py-3"
      >
        {totals.map(([o, n]) => (
          <li
            key={o}
            className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700"
          >
            {outcomeLabel(o)} <span className="tabular-nums">{n}</span>
          </li>
        ))}
      </ul>
      <ul aria-label="Ticks">
        {ticks.map((tick) => (
          <TickRow key={tick.ticked_at} tick={tick} />
        ))}
      </ul>
      <nav
        aria-label="Decision log pagination"
        className="flex items-center justify-between gap-4 px-4 py-3 text-sm text-slate-600"
      >
        <button
          type="button"
          onClick={() => setPage((p) => Math.max(0, p - 1))}
          disabled={!hasPrev}
          className="rounded border border-slate-300 px-3 py-1 font-medium text-slate-700 enabled:hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Previous
        </button>
        <span className="tabular-nums">
          Page {page + 1} of {pageCount}
        </span>
        <button
          type="button"
          onClick={() => setPage((p) => p + 1)}
          disabled={!hasNext}
          className="rounded border border-slate-300 px-3 py-1 font-medium text-slate-700 enabled:hover:bg-slate-50 disabled:cursor-not-allowed disabled:opacity-40"
        >
          Next
        </button>
      </nav>
    </Panel>
  );
}

/** Date-only display of an ISO timestamp, or an em dash when absent. */
function dateOnly(value: string | null | undefined): string {
  return value ? new Date(value).toLocaleDateString() : '—';
}

/** Human label + accent for a session's stop reason (tolerant of nulls). */
function stopReasonInfo(reason: string | null): {
  label: string;
  className: string;
} {
  if (reason === 'drawdown_kill_switch') {
    return {
      label: 'Stopped by the drawdown kill-switch',
      className: 'border-amber-300 bg-amber-50 text-amber-800',
    };
  }
  if (reason === 'manual') {
    return {
      label: 'Stopped manually',
      className: 'border-slate-300 bg-slate-50 text-slate-700',
    };
  }
  if (reason === 'orchestrator') {
    return {
      label: 'Stopped by its orchestrator',
      className: 'border-slate-300 bg-slate-50 text-slate-700',
    };
  }
  if (reason === 'idle') {
    return {
      label: 'Retired by its orchestrator (no trades)',
      className: 'border-slate-300 bg-slate-50 text-slate-700',
    };
  }
  return {
    label: 'Stopped (reason not recorded)',
    className: 'border-slate-300 bg-slate-50 text-slate-600',
  };
}

/**
 * A best/worst round-trip tile for the session summary: realized P&L as the value,
 * with the exact entry→exit fills (qty, price, date) as the hint.
 */
function SummaryTradeTile({
  label,
  trade,
}: {
  label: string;
  trade: TradeExtreme | null;
}) {
  if (trade === null) {
    return <KpiTile label={label} value="—" hint="No closed trades" />;
  }
  return (
    <KpiTile
      label={label}
      value={<PnlValue value={trade.realised_pnl} />}
      hint={
        <>
          {trade.ticker} · {formatQuantity(trade.quantity)} sh
          <br />
          {formatCurrency(trade.entry_price)} ({dateOnly(trade.entry_at)}) →{' '}
          {formatCurrency(trade.exit_price)} ({dateOnly(trade.exit_at)})
        </>
      }
    />
  );
}

/** The curated stats grid of the session summary. */
function SummaryStatsGrid({ stats }: { stats: SessionSummaryStats }) {
  const maxDrawdown =
    stats.max_drawdown === 0 ? (
      '0.00%'
    ) : (
      <span className="text-red-700">−{formatPercent(stats.max_drawdown)}</span>
    );
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <KpiTile
        label="Final value"
        value={formatCurrency(stats.final_value)}
        hint={`From ${formatCurrency(stats.allocated_capital)} allocated`}
      />
      <KpiTile
        label="Total return"
        value={
          <span className={pnlClass(stats.total_return_pct)}>
            {formatPercent(stats.total_return_pct)}
          </span>
        }
        hint={<PnlValue value={stats.total_return} />}
      />
      <KpiTile
        label="Peak value"
        value={formatCurrency(stats.peak_value)}
        hint="High-water mark"
      />
      <KpiTile
        label="Maximum drawdown"
        value={maxDrawdown}
        hint="Worst peak-to-trough"
      />
      <KpiTile
        label="Lifespan"
        value={`${stats.lifespan_days} day${stats.lifespan_days === 1 ? '' : 's'}`}
        hint={`Stopped ${dateOnly(stats.stopped_at)}`}
      />
      <KpiTile
        label="Closed trades"
        value={String(stats.trade_count)}
        hint={
          stats.win_rate === null
            ? 'No closed trades'
            : `${formatPercent(stats.win_rate, 0)} win rate`
        }
      />
      <SummaryTradeTile label="Best trade" trade={stats.best_trade} />
      <SummaryTradeTile label="Worst trade" trade={stats.worst_trade} />
      <BenchmarkTile
        benchmark={stats.benchmark}
        benchmarkReturnPct={stats.benchmark_return_pct}
        excessReturnPct={stats.excess_return_pct}
      />
    </div>
  );
}

/** Render the cached AI narrative markdown: a bold lead line then paragraphs. */
function SummaryNarrative({ narrative }: { narrative: string }) {
  const paragraphs = narrative
    .split(/\n{2,}/)
    .map((p) => p.trim())
    .filter((p) => p.length > 0);
  return (
    <div className="flex flex-col gap-2">
      {paragraphs.map((paragraph, i) => {
        const lead = paragraph.match(/^\*\*(.+)\*\*$/);
        if (lead) {
          return (
            <p key={i} className="text-sm font-semibold text-slate-900">
              {lead[1]}
            </p>
          );
        }
        return (
          <p key={i} className="text-sm leading-relaxed text-slate-700">
            {paragraph.replace(/\*\*/g, '')}
          </p>
        );
      })}
    </div>
  );
}

/**
 * The stopped-session summary: a stop reason + date banner, the curated stats
 * grid, and the cached AI narrative (lazily generated on first view). Rendered
 * only for a stopped session — returns nothing for an active or loading bot.
 */
function SessionSummary({ sessionId }: { sessionId: string }) {
  const { data: bot } = useBotSession(sessionId);
  const isStopped = bot?.status === 'stopped';
  const { data, isPending, isError, error, refetch } = useBotSummary(sessionId, isStopped);

  if (!bot || !isStopped) return null;

  const reason = stopReasonInfo(data?.stats.stop_reason ?? null);

  return (
    <Panel
      title="Session summary"
      isPending={isPending}
      isError={isError}
      error={error}
      onRetry={() => void refetch()}
      isEmpty={!data}
      emptyText="No summary available."
    >
      <div className="flex flex-col gap-4 p-4">
        {data && (
          <>
            <p
              data-testid="summary-stop-banner"
              className={`inline-flex items-center gap-2 self-start rounded border px-3 py-2 text-sm ${reason.className}`}
            >
              <span aria-hidden="true">■</span>
              {reason.label} · {ts(data.stats.stopped_at)}
            </p>
            <SummaryStatsGrid stats={data.stats} />
            <div>
              <h3 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">
                AI recap
              </h3>
              {data.narrative ? (
                <>
                  <SummaryNarrative narrative={data.narrative} />
                  {data.generated_at && (
                    <p className="mt-3 text-xs text-slate-400">
                      Generated {formatRelativeTime(data.generated_at)}
                    </p>
                  )}
                </>
              ) : (
                <p
                  data-testid="summary-narrative-placeholder"
                  className="text-sm text-slate-500"
                >
                  An AI recap could not be generated right now. Reopen this page to
                  try again.
                </p>
              )}
            </div>
          </>
        )}
      </div>
    </Panel>
  );
}

export function BotSessionPage() {
  const { id = '' } = useParams<{ id: string }>();
  return (
    <section className="flex flex-col gap-6">
      <BackLink sessionId={id} />
      <FailureBanner sessionId={id} />
      <SessionHeader sessionId={id} />
      <KpiRow sessionId={id} />
      <SessionSummary sessionId={id} />
      <PositionsPanel sessionId={id} />
      <BotValueChart sessionId={id} />
      <TradesPanel sessionId={id} />
      <RecentDecisionsPanel sessionId={id} />
      <OrdersPanel owner="bot" ownerId={id} />
    </section>
  );
}

export default BotSessionPage;
