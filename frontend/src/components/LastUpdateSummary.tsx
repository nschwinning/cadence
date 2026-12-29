import { Link } from 'react-router-dom';
import type { AutomaticUpdate } from '../types/api';

/** The last automatic update of a list: when it ran, how it ended, and a link to its details. */
export function LastUpdateSummary({
  update,
  changes,
  detailPath,
}: {
  readonly update: AutomaticUpdate;
  readonly changes: string;
  readonly detailPath: string;
}) {
  return (
    <div className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold text-slate-900">
        Last update: {new Date(update.started_at).toLocaleString()}
      </h3>
      {update.status === 'running' && (
        <p className="text-sm text-slate-500">The update is running.</p>
      )}
      {update.status === 'failed' && (
        <div
          role="alert"
          className="rounded border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-800"
        >
          <p className="font-semibold">The update failed.</p>
          <p className="mt-1 whitespace-pre-wrap break-words">{update.error}</p>
        </div>
      )}
      {update.status !== 'running' && <p className="text-sm text-slate-600">{changes}</p>}
      <Link
        to={detailPath}
        className="self-start text-sm font-medium text-emerald-700 hover:text-emerald-800 hover:underline"
      >
        Show details
      </Link>
    </div>
  );
}
