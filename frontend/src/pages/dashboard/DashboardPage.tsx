import { useEffect, useRef, useState } from 'react';
import { useHealth } from '../../api/health';
import {
  useDashboardAiCosts,
  useDashboardHoldingsOverlap,
  useDashboardOverview,
} from '../../api/dashboard';
import type { DashboardRange } from '../../types/api';
import { AiCostBreakdown } from '../../components/dashboard/AiCostBreakdown';
import { AccountStateTile } from '../../components/dashboard/AccountStateTile';
import { QueryErrorState } from '../../components/QueryErrorState';
import { HealthSection } from '../../components/dashboard/HealthSection';
import { RangeSelector } from './RangeSelector';
import { ValueTiles, PerformanceTiles } from './HeroTiles';
import { CombinedEquityChart } from './CombinedEquityChart';
import { PortfolioLeaderboard } from './PortfolioLeaderboard';
import { AutomationPanel } from './AutomationPanel';
import { RecentActivityFeed } from './RecentActivityFeed';
import { UniverseSection } from './UniverseSection';
import { HoldingsOverlapSection } from './HoldingsOverlapSection';
import { overPhrase } from './rangeLabel';
import { FreshnessBadge } from '../paper-trading/PaperTradingSessionPage';

/**
 * Dashboard — the daily-driver landing view. A global broker-style range selector
 * drives every section: hero performance tiles, the combined equity curve (with a
 * portfolio selection that also filters the tiles and leaderboard), the portfolio
 * leaderboard, the automation panel and recent-activity feed, and the universe
 * section. All figures aggregate over ACTIVE paper-trading sessions only and come
 * from a single range-scoped overview fetch; selection changes re-aggregate on the
 * client without refetching.
 */

/** Compact backend/database status indicator shown in the header. */
function HealthIndicator() {
  const { data, isPending, isError } = useHealth();

  let dotClass = 'bg-slate-300';
  let label = 'Checking status…';
  if (isError) {
    dotClass = 'bg-red-500';
    label = 'Backend unreachable';
  } else if (!isPending && data) {
    if (data.database === 'connected') {
      dotClass = 'bg-emerald-500';
      label = 'Backend & database OK';
    } else {
      dotClass = 'bg-amber-500';
      label = 'Degraded — database disconnected';
    }
  }

  return (
    <span
      className="inline-flex items-center gap-2 text-sm text-slate-600"
      role="status"
    >
      <span
        aria-hidden="true"
        className={`inline-block h-2.5 w-2.5 rounded-full ${dotClass}`}
      />
      {label}
    </span>
  );
}

/**
 * US equity market open/closed indicator shown in the header. Explains why the
 * live "Total value" moves while the market is closed (crypto is priced live,
 * equities are frozen to their last official close). Driven by the overview's
 * `market_open` flag, which defaults to open when the broker clock is unreachable.
 */
function MarketStateBadge({ open }: { open: boolean | undefined }) {
  if (open === undefined) return null;

  const dotClass = open ? 'bg-emerald-500' : 'bg-slate-400';
  const label = open ? 'Market open' : 'Market closed';

  return (
    <span
      className="inline-flex items-center gap-2 text-sm text-slate-600"
      role="status"
    >
      <span
        aria-hidden="true"
        className={`inline-block h-2.5 w-2.5 rounded-full ${dotClass}`}
      />
      {label}
    </span>
  );
}

/**
 * A labelled dashboard scope band: a heading (with an optional trailing chip/badge
 * and a docked control such as the range selector) over its content. The bands make
 * each figure's scope legible — point-in-time value, range-scoped performance, and
 * current-composition universe read as three distinct regions.
 */
function ScopeBand({
  title,
  badge,
  control,
  children,
}: {
  title: string;
  badge?: React.ReactNode;
  control?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-2">
          <h2 className="text-sm font-semibold uppercase tracking-wide text-slate-500">
            {title}
          </h2>
          {badge}
        </div>
        {control}
      </div>
      {children}
    </section>
  );
}

export function DashboardPage() {
  const [range, setRange] = useState<DashboardRange>('1M');
  const { data, isPending, isError, isPlaceholderData, error, refetch, isFetching } =
    useDashboardOverview(range);
  // All-time + range-independent, so a separate fetch from the overview.
  const { data: aiCosts } = useDashboardAiCosts();
  // Current holdings, range-independent and refreshed slowly.
  const { data: holdingsOverlap } = useDashboardHoldingsOverlap();

  const sessions = data?.sessions ?? [];
  const sessionIds = sessions.map((s) => s.id);
  const idsKey = sessionIds.join(',');

  // Selection filters the whole dashboard. New sessions default to selected;
  // deselections persist across range changes; vanished sessions are dropped.
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const knownIdsRef = useRef<Set<string>>(new Set());
  useEffect(() => {
    // Snapshot the previously-known ids before updating the ref: the functional
    // state update below is deferred to render, so it must not read the ref after
    // we reassign it (that would hide every newly-arrived session).
    const known = knownIdsRef.current;
    setSelectedIds((prev) => {
      const next = new Set(prev);
      for (const id of sessionIds) {
        if (!known.has(id)) next.add(id);
      }
      for (const id of [...next]) {
        if (!sessionIds.includes(id)) next.delete(id);
      }
      return next;
    });
    knownIdsRef.current = new Set(sessionIds);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idsKey]);

  const toggle = (id: string) =>
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const selectedSessions = sessions.filter((s) => selectedIds.has(s.id));

  return (
    <section className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Dashboard
        </h1>
        <div className="inline-flex items-center gap-4">
          <MarketStateBadge open={data?.market_open} />
          <HealthIndicator />
        </div>
      </div>

      {isPending && (
        <p role="status" aria-live="polite" className="text-lg text-slate-500">
          Loading overview…
        </p>
      )}

      {isError && (
        <QueryErrorState
          title="Overview unavailable"
          error={error}
          onRetry={() => void refetch()}
          retrying={isFetching}
        />
      )}

      {!isPending && !isError && data && (
        <div className="flex flex-col gap-6">
          {!data.broker_reachable && (
            <p
              role="alert"
              data-testid="broker-unreachable-banner"
              className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm font-medium text-amber-900"
            >
              Broker unreachable — showing last known values
            </p>
          )}
          {sessions.length === 0 && (
            <p className="text-slate-500">
              No active paper-trading sessions. Start one to see performance here.
            </p>
          )}

          <ScopeBand
            title="Portfolio value"
            badge={<FreshnessBadge kind="live" />}
          >
            <ValueTiles sessions={selectedSessions} />
          </ScopeBand>

          <ScopeBand title="Account & health">
            {/* Stretched rows: both cards share the taller one's height. */}
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <AccountStateTile />
              <HealthSection tickHealth={data.tick_health} automation={data.automation} />
            </div>
          </ScopeBand>

          <ScopeBand
            title={`Performance · ${overPhrase(range)}`}
            badge={
              isPlaceholderData ? (
                <span
                  role="status"
                  aria-live="polite"
                  className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-400"
                >
                  <span
                    aria-hidden="true"
                    className="inline-block h-1.5 w-1.5 animate-pulse rounded-full bg-slate-400"
                  />
                  Updating…
                </span>
              ) : undefined
            }
            control={<RangeSelector value={range} onChange={setRange} />}
          >
            <div
              className={
                isPlaceholderData
                  ? 'flex flex-col gap-6 opacity-60 transition-opacity'
                  : 'flex flex-col gap-6 transition-opacity'
              }
            >
              <PerformanceTiles sessions={selectedSessions} range={range} />

              <CombinedEquityChart
                sessions={sessions}
                selectedIds={selectedIds}
                onToggle={toggle}
                benchmarkSeries={data.benchmark_series}
              />

              <PortfolioLeaderboard
                sessions={selectedSessions}
                range={range}
              />
            </div>
          </ScopeBand>

          {holdingsOverlap && (
            <ScopeBand
              title="Portfolio behaviour"
              badge={
                <span className="inline-flex items-baseline gap-2">
                  <FreshnessBadge kind="live" />
                  <span className="text-xs text-slate-500">Current holdings</span>
                </span>
              }
            >
              <HoldingsOverlapSection data={holdingsOverlap} />
            </ScopeBand>
          )}

          {aiCosts && (
            <ScopeBand title="AI cost">
              <AiCostBreakdown data={aiCosts} />
            </ScopeBand>
          )}

          <ScopeBand title="Universes">
            <UniverseSection
              balances={data.universe_balances}
              performers={data.universe_performers}
              range={range}
            />
          </ScopeBand>

          <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-2">
            <AutomationPanel automation={data.automation} />
            <RecentActivityFeed entries={data.recent_activity} />
          </div>
        </div>
      )}
    </section>
  );
}

export default DashboardPage;
