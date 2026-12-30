import { useCallback, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  BACKTESTS_PAGE_SIZE,
  isLiveBacktest,
  useBacktests,
  useCancelBacktest,
  useDeleteBacktest,
} from '../../api/backtests';
import { describeRequestError } from '../../api/errors';
import { useIsOwn } from '../../api/me';
import { useHasRole } from '../../auth/useRoles';
import { RequireRole } from '../../auth/RequireRole';
import { AllUsersToggle, ownerLabel } from '../../components/AllUsersToggle';
import { BUTTON_CLASS, Card, TH_CLASS } from '../../components/Card';
import { Modal } from '../../components/Modal';
import { Pagination } from '../../components/Pagination';
import { QueryErrorState } from '../../components/QueryErrorState';
import { formatTooltipDate } from '../../lib/format';
import { UNIVERSE_NAMES } from '../../lib/universes';
import type { BacktestListItem, BacktestRunSummary } from '../../types/api';
import { StartBacktestForm } from './StartBacktestForm';
import {
  BAR_SIZE_LABELS,
  BacktestProgress,
  BacktestStatusBadge,
  KIND_LABELS,
  PRIMARY_BUTTON_CLASS,
  SignedReturn,
} from './backtestUi';

function RunActions({ run }: { run: BacktestListItem }) {
  const isOwn = useIsOwn(run.owner_user_id);
  const canTrade = useHasRole('trader');
  const cancel = useCancelBacktest();
  const remove = useDeleteBacktest();
  const [confirming, setConfirming] = useState(false);
  if (!isOwn || !canTrade) return null;

  const failed = [cancel, remove].find((mutation) => mutation.isError);
  return (
    <div className="flex flex-col items-end gap-1">
      {isLiveBacktest(run.status) && (
        <button
          type="button"
          onClick={() => cancel.mutate(run.id)}
          disabled={cancel.isPending}
          className={BUTTON_CLASS}
        >
          {cancel.isPending ? 'Cancelling…' : 'Cancel'}
        </button>
      )}
      {!isLiveBacktest(run.status) && !confirming && (
        <button type="button" onClick={() => setConfirming(true)} className={BUTTON_CLASS}>
          Delete
        </button>
      )}
      {!isLiveBacktest(run.status) && confirming && (
        <span
          role="group"
          aria-label="Confirm delete"
          className="flex items-center gap-2 rounded border border-red-200 bg-red-50 px-2 py-1"
        >
          <span className="text-xs text-red-800">Delete with all results?</span>
          <button
            type="button"
            onClick={() => remove.mutate(run.id)}
            disabled={remove.isPending}
            className="rounded bg-red-600 px-2 py-1 text-xs font-medium text-white hover:bg-red-700 disabled:opacity-60"
          >
            Confirm delete
          </button>
          <button
            type="button"
            onClick={() => setConfirming(false)}
            className="text-xs text-slate-600 underline"
          >
            Keep
          </button>
        </span>
      )}
      {failed && (
        <p role="alert" className="text-xs text-red-700">
          {describeRequestError(failed.error).message}
        </p>
      )}
    </div>
  );
}

const NO_VALUE = <span className="text-slate-400">—</span>;

function BestCombination({ run }: { run: BacktestRunSummary }) {
  if (run.best === null) return NO_VALUE;
  return (
    <div>
      <p className="text-slate-900">
        {run.best.preset_name} · {BAR_SIZE_LABELS[run.best.bar_size]}
      </p>
      <p className="text-xs tabular-nums text-slate-500">
        Selection <SignedReturn value={run.best.selection?.total_return} /> · Test{' '}
        <SignedReturn value={run.best.test?.total_return} />
      </p>
    </div>
  );
}

function RunRow({ run, showOwner }: { run: BacktestListItem; showOwner: boolean }) {
  // Bar sizes, presets and a best combination exist only for bot runs.
  const botRun = run.kind === 'bots' ? run : null;
  return (
    <tr className="border-b border-slate-100 align-top hover:bg-slate-50">
      <td className="px-4 py-3 font-semibold">
        <Link
          to={botRun ? `/backtests/${run.id}` : `/backtests/portfolio/${run.id}`}
          className="text-emerald-700 hover:text-emerald-800 hover:underline"
        >
          {new Date(run.created_at).toLocaleString()}
        </Link>
      </td>
      <td className="px-4 py-3 text-slate-700">
        {KIND_LABELS[run.kind]}
        {run.kind === 'portfolio' && ` · ${UNIVERSE_NAMES[run.universe]}`}
      </td>
      <td className="px-4 py-3">
        <div className="flex flex-col items-start gap-1">
          <BacktestStatusBadge status={run.status} />
          {isLiveBacktest(run.status) && <BacktestProgress run={run} />}
          {run.error !== null && (
            <span className="max-w-xs text-xs text-red-700">{run.error}</span>
          )}
        </div>
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-slate-700">
        {formatTooltipDate(run.start)} – {formatTooltipDate(run.end)}
      </td>
      <td className="px-4 py-3 text-slate-700">
        {botRun ? botRun.bar_sizes.map((size) => BAR_SIZE_LABELS[size]).join(', ') : NO_VALUE}
      </td>
      <td className="px-4 py-3 text-right tabular-nums text-slate-700">{run.stock_count}</td>
      <td
        className="px-4 py-3 text-right tabular-nums text-slate-700"
        title={botRun?.preset_names.join(', ')}
      >
        {botRun ? botRun.preset_names.length : NO_VALUE}
      </td>
      <td className="px-4 py-3">
        {botRun ? <BestCombination run={botRun} /> : NO_VALUE}
      </td>
      {showOwner && <td className="px-4 py-3 text-slate-600">{ownerLabel(run.owner)}</td>}
      <td className="px-4 py-3">
        <RunActions run={run} />
      </td>
    </tr>
  );
}

/** The user's backtests with the form to start one. */
export function BacktestsPage() {
  const [page, setPage] = useState(0);
  const [allUsers, setAllUsers] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const runs = useBacktests(page, allUsers);
  // Stable, because the dialog takes the focus back whenever its handler changes and
  // this page re-renders with every poll.
  const closeForm = useCallback(() => setFormOpen(false), []);

  const handleStarted = () => {
    closeForm();
    setPage(0);
  };

  return (
    <section className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">Backtests</h1>
        <RequireRole role="trader">
          <button type="button" onClick={() => setFormOpen(true)} className={PRIMARY_BUTTON_CLASS}>
            New backtest
          </button>
        </RequireRole>
      </div>

      <Modal open={formOpen} onClose={closeForm} title="Start a backtest">
        <StartBacktestForm onStarted={handleStarted} />
      </Modal>

      <Card
        title="Runs"
        actions={
          <AllUsersToggle
            checked={allUsers}
            onChange={(checked) => {
              setAllUsers(checked);
              setPage(0);
            }}
          />
        }
      >
        {runs.isPending && (
          <p role="status" className="p-6 text-slate-500">
            Loading backtests…
          </p>
        )}
        {runs.isError && (
          <QueryErrorState
            className="m-4"
            title="Backtests unavailable"
            error={runs.error}
            onRetry={() => void runs.refetch()}
            retrying={runs.isFetching}
          />
        )}
        {runs.data?.total === 0 && (
          <p className="p-6 text-slate-500">
            No backtests yet. A backtest runs bot presets or the portfolio rules over past prices,
            without placing orders.
          </p>
        )}
        {runs.data && runs.data.total > 0 && (
          <>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[1000px] border-collapse text-sm">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50">
                    <th className={TH_CLASS}>Started</th>
                    <th className={TH_CLASS}>Type</th>
                    <th className={TH_CLASS}>Status</th>
                    <th className={TH_CLASS}>Period</th>
                    <th className={TH_CLASS}>Bar sizes</th>
                    <th className={`${TH_CLASS} text-right`}>Stocks</th>
                    <th className={`${TH_CLASS} text-right`}>Presets</th>
                    <th className={TH_CLASS}>Best in the selection period</th>
                    {allUsers && <th className={TH_CLASS}>Owner</th>}
                    <th className={TH_CLASS}>
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {runs.data.items.map((run) => (
                    <RunRow key={run.id} run={run} showOwner={allUsers} />
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination
              page={page}
              pageSize={BACKTESTS_PAGE_SIZE}
              total={runs.data.total}
              onPageChange={setPage}
              label="backtests"
            />
          </>
        )}
      </Card>
    </section>
  );
}
