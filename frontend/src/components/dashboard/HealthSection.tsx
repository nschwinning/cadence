import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useAccount } from '../../api/account';
import { useMigrateModels, useModels } from '../../api/paperTrading';
import { formatRelativeTime } from '../../lib/format';
import type {
  DashboardAutomationSummary,
  DashboardRetiredModelSession,
  DashboardTickHealth,
} from '../../types/api';

const CARD_CLASS = 'h-full rounded-lg border border-slate-200 bg-white shadow-sm';
const ALERT_CLASS = 'rounded border border-red-300 bg-red-50 p-2 text-sm text-red-800';

interface Consistency {
  orphans: number;
  shortfalls: number;
  shorts: number;
  unresolved: number;
}

/** Counts of account inconsistencies from the Account page data, or null if unreadable. */
function useConsistency(): { counts: Consistency | null; pending: boolean } {
  const { data, isPending, isError } = useAccount();
  if (isPending) return { counts: null, pending: true };
  if (isError || !data?.broker_available) return { counts: null, pending: false };
  const positions = data.positions ?? [];
  const count = (status: string) => positions.filter((p) => p.status === status).length;
  return {
    counts: {
      orphans: count('orphan'),
      shortfalls: count('shortfall'),
      shorts: count('short'),
      unresolved: (data.unresolved_orders ?? []).length,
    },
    pending: false,
  };
}

const isOrchestrator = (s: DashboardRetiredModelSession) => s.kind === 'orchestrator';

/** "portfolios", "orchestrators" or "portfolios and orchestrators" for a set of members. */
function memberNoun(members: DashboardRetiredModelSession[]): string {
  const orchestrators = members.some(isOrchestrator);
  const portfolios = members.some((m) => !isOrchestrator(m));
  if (orchestrators && portfolios) return 'portfolios and orchestrators';
  return orchestrators ? 'orchestrators' : 'portfolios';
}

/** What stops working for a group: portfolios rebalance, orchestrators make decision runs. */
function runsFailing(members: DashboardRetiredModelSession[]): string {
  const orchestrators = members.some(isOrchestrator);
  const portfolios = members.some((m) => !isOrchestrator(m));
  if (orchestrators && portfolios) return 'rebalances and decision runs';
  return orchestrators ? 'decision runs' : 'rebalances';
}

/**
 * Portfolios and orchestrators still on a retired model, grouped by that model, each group
 * with a "Migrate to…" picker (non-retired models only) that moves the whole group in one step.
 */
function RetiredModelList({ sessions }: { sessions: DashboardRetiredModelSession[] }) {
  const { data: models } = useModels();
  const migrate = useMigrateModels();
  const [targets, setTargets] = useState<Record<string, string>>({});
  const options = (Array.isArray(models) ? models : []).filter((m) => !m.retired);
  const nameOf = (id: string) =>
    (Array.isArray(models) ? models : []).find((m) => m.id === id)?.name ?? id;
  const groups = [...new Set(sessions.map((s) => s.model))];

  return (
    <div role="alert" className={ALERT_CLASS} data-testid="retired-models">
      <p className="font-medium">
        {sessions.length}{' '}
        {sessions.length === 1
          ? `${isOrchestrator(sessions[0]) ? 'orchestrator' : 'portfolio'} uses`
          : `${memberNoun(sessions)} use`}{' '}
        a retired model
      </p>
      {groups.map((model) => {
        const members = sessions.filter((s) => s.model === model);
        const noun = memberNoun(members);
        const target = targets[model] ?? '';
        return (
          <div key={model} className="mt-1 flex flex-col gap-1">
            <p className="text-xs">
              {nameOf(model)} is retired by the provider — {runsFailing(members)} using it will fail until
              these {noun} move to another model.
            </p>
            <ul className="flex flex-col gap-0.5">
              {members.map((s) => (
                <li key={s.id}>
                  <Link
                    to={isOrchestrator(s) ? `/orchestrators/${s.id}` : `/paper-trading/${s.id}`}
                    className="font-medium underline"
                  >
                    {s.display_name}
                  </Link>
                  {isOrchestrator(s) && <span className="ml-1 text-xs">(orchestrator)</span>}
                </li>
              ))}
            </ul>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              <select
                aria-label={`Migrate ${nameOf(model)} ${noun} to`}
                className="rounded border border-red-300 bg-white px-2 py-1 text-sm text-slate-900"
                value={target}
                disabled={migrate.isPending}
                onChange={(e) => setTargets((prev) => ({ ...prev, [model]: e.target.value }))}
              >
                <option value="">Migrate to…</option>
                {options.map((m) => (
                  <option key={m.id} value={m.id}>
                    {m.name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                disabled={!target || migrate.isPending}
                onClick={() => migrate.mutate({ fromModel: model, toModel: target })}
                className="rounded border border-red-300 bg-white px-3 py-1 text-sm font-medium text-red-800 hover:bg-red-100 disabled:opacity-60"
              >
                {migrate.isPending ? 'Migrating…' : 'Migrate'}
              </button>
            </div>
          </div>
        );
      })}
      {migrate.isError && (
        <p role="alert" className="mt-1 text-xs">
          Could not migrate. Try again.
        </p>
      )}
    </div>
  );
}

function CountChip({ value, label }: { value: number; label: string }) {
  return (
    <span
      className={`rounded px-1.5 py-0.5 text-xs font-medium ${
        value > 0 ? 'bg-red-100 text-red-800' : 'bg-slate-100 text-slate-500'
      }`}
    >
      {value} {label}
    </span>
  );
}

/**
 * Health — everything on the dashboard that needs the operator's attention without
 * opening a bot or the Account page: whether the strategy-bot tick is running (stale or
 * crashed), which bots are failing (with their error), and whether the broker account
 * still matches Cadence's records (orphans, shortfalls, shorts, unresolved orders).
 * Range- and selection-independent.
 */
export function HealthSection({
  tickHealth,
  automation,
}: {
  tickHealth: DashboardTickHealth;
  automation?: DashboardAutomationSummary;
}) {
  const { latest, stale, failing_bots: failing } = tickHealth;
  const failingSessions = automation?.failing_sessions ?? [];
  const retiredSessions = automation?.retired_model_sessions ?? [];
  const retiredRecommender = automation?.recommender_model_retired ?? null;
  const { counts, pending } = useConsistency();
  const inconsistent =
    counts !== null &&
    counts.orphans + counts.shortfalls + counts.shorts + counts.unresolved > 0;
  const healthy =
    !stale &&
    !latest?.error &&
    failing.length === 0 &&
    failingSessions.length === 0 &&
    retiredSessions.length === 0 &&
    retiredRecommender === null &&
    counts !== null &&
    !inconsistent;

  return (
    <div className={`${CARD_CLASS} flex flex-col gap-3 p-4`} data-testid="health-section">
      <div className="flex items-center justify-between gap-3">
        <h3 className="text-lg font-semibold text-slate-900">Health</h3>
        {healthy && (
          <span className="inline-flex items-center gap-1.5 text-sm font-medium text-emerald-700">
            <span aria-hidden="true" className="h-2 w-2 rounded-full bg-emerald-500" />
            All healthy
          </span>
        )}
      </div>

      <div className="flex flex-col gap-2">
        <p className="text-sm text-slate-600" data-testid="latest-tick">
          {latest
            ? `Bot ticks: last ran ${formatRelativeTime(latest.ran_at)} — ${latest.processed} processed, ${latest.failed} failed`
            : 'Bot ticks: none recorded yet'}
        </p>
        {stale && (
          <p role="alert" className={ALERT_CLASS}>
            Bot ticks have stopped: none has run for more than 15 minutes while the market is
            open.
          </p>
        )}
        {latest?.error && (
          <p role="alert" className={ALERT_CLASS}>
            The last tick crashed: {latest.error}
          </p>
        )}
        {failing.length > 0 && (
          <div role="alert" className={ALERT_CLASS}>
            <p className="font-medium">
              {failing.length} {failing.length === 1 ? 'bot is' : 'bots are'} failing
            </p>
            <ul className="mt-1 flex flex-col gap-1">
              {failing.map((bot) => (
                <li key={bot.id}>
                  <Link to={`/bots/${bot.id}`} className="font-medium underline">
                    {bot.display_name}
                  </Link>{' '}
                  — {bot.consecutive_failures} failed{' '}
                  {bot.consecutive_failures === 1 ? 'tick' : 'ticks in a row'}
                  {bot.last_failure_error && (
                    <span className="block text-xs">{bot.last_failure_error}</span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}
        {failingSessions.length > 0 && (
          <div role="alert" className={ALERT_CLASS} data-testid="rebalance-failures">
            <p className="font-medium">
              {failingSessions.length}{' '}
              {failingSessions.length === 1
                ? 'portfolio failed its latest rebalance'
                : 'portfolios failed their latest rebalance'}
            </p>
            <ul className="mt-1 flex flex-col gap-1">
              {failingSessions.map((s) => (
                <li key={s.id}>
                  <Link to={`/paper-trading/${s.id}`} className="font-medium underline">
                    {s.display_name}
                  </Link>
                  {s.model !== null && ` — ${s.model}`}
                  {s.model_retired ? ' (retired)' : ''}
                  {s.error && <span className="block text-xs">{s.error}</span>}
                </li>
              ))}
            </ul>
          </div>
        )}
        {retiredRecommender && (
          <div role="alert" className={ALERT_CLASS} data-testid="retired-recommender">
            <p className="font-medium">The recommender model is retired</p>
            <p className="text-xs">
              {retiredRecommender.model} is retired by the provider — asset recommendations,
              the universe evaluation and bot summaries will fail until another model is
              chosen.{' '}
              <Link to="/admin#recommender-model" className="font-medium underline">
                Change it in Admin
              </Link>
            </p>
          </div>
        )}
        {retiredSessions.length > 0 && <RetiredModelList sessions={retiredSessions} />}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
        {pending ? (
          <p className="text-sm text-slate-500">Checking the broker account…</p>
        ) : counts === null ? (
          <p className="text-sm text-slate-500">Broker account unavailable</p>
        ) : inconsistent ? (
          <span className="flex flex-wrap items-center gap-1.5" data-testid="consistency">
            <span className="text-sm text-slate-600">Account:</span>
            <CountChip value={counts.orphans} label="orphans" />
            <CountChip value={counts.shortfalls} label="shortfalls" />
            <CountChip value={counts.shorts} label="shorts" />
            <CountChip value={counts.unresolved} label="unresolved orders" />
          </span>
        ) : (
          <p className="text-sm text-slate-600" data-testid="consistency">
            Account matches Cadence’s records.
          </p>
        )}
        <Link
          to="/account"
          className="text-sm font-medium text-emerald-700 hover:text-emerald-800 hover:underline"
        >
          Account →
        </Link>
      </div>
    </div>
  );
}

export default HealthSection;
