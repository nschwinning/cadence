import type {
  BacktestBarSize,
  BacktestListItem,
  BacktestSegment,
  BacktestStatus,
} from '../../types/api';
import { formatSignedPercent, signClass } from '../orchestrators/orchestratorUi';

export const BAR_SIZES: readonly BacktestBarSize[] = ['5Min', '1Hour', '1Day'];

export const BAR_SIZE_LABELS: Readonly<Record<BacktestBarSize, string>> = {
  '5Min': '5 minutes',
  '1Hour': '1 hour',
  '1Day': '1 day',
};

export const SEGMENT_LABELS: Readonly<Record<BacktestSegment, string>> = {
  selection: 'Selection period',
  test: 'Test period',
};

export const KIND_LABELS: Readonly<Record<BacktestListItem['kind'], string>> = {
  bots: 'Bots',
  portfolio: 'Portfolio',
};

export const PRIMARY_BUTTON_CLASS =
  'rounded bg-emerald-500 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-1 disabled:cursor-not-allowed disabled:opacity-60';

const STATUS_STYLES: Readonly<Record<BacktestStatus, string>> = {
  queued: 'bg-sky-100 text-sky-800',
  running: 'bg-sky-100 text-sky-800',
  succeeded: 'bg-emerald-100 text-emerald-800',
  failed: 'bg-red-100 text-red-800',
  cancelled: 'bg-slate-100 text-slate-600',
};

export function BacktestStatusBadge({ status }: { status: BacktestStatus }) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium capitalize ${STATUS_STYLES[status]}`}
    >
      {status}
    </span>
  );
}

/** What a live run is doing and how many of its simulations are done. */
export function BacktestProgress({
  run,
}: {
  run: Pick<BacktestListItem, 'kind' | 'step' | 'combinations_done' | 'combinations_total'>;
}) {
  return (
    <div className="flex flex-col gap-1">
      <progress
        aria-label="Progress"
        value={run.combinations_done}
        max={run.combinations_total}
        className="h-1.5 w-32 appearance-none overflow-hidden rounded bg-slate-200 [&::-moz-progress-bar]:bg-emerald-500 [&::-webkit-progress-bar]:bg-slate-200 [&::-webkit-progress-value]:bg-emerald-500"
      />
      <span className="text-xs text-slate-500">
        {run.combinations_done} of {run.combinations_total}{' '}
        {run.kind === 'bots' ? 'combinations' : 'simulations'}
        {run.step !== null && ` · ${run.step}`}
      </span>
    </div>
  );
}

/** A signed return in its gain/loss colour; a dash when it cannot be computed. */
export function SignedReturn({ value }: { value: number | null | undefined }) {
  if (value === null || value === undefined) return <span className="text-slate-400">—</span>;
  return <span className={signClass(value)}>{formatSignedPercent(value)}</span>;
}

/** A holding time in its largest fitting unit, e.g. "45 min", "3.5 h" or "2.0 days". */
export function formatHoldingTime(seconds: number): string {
  if (seconds < 3_600) return `${Math.round(seconds / 60)} min`;
  if (seconds < 86_400) return `${(seconds / 3_600).toFixed(1)} h`;
  return `${(seconds / 86_400).toFixed(1)} days`;
}
