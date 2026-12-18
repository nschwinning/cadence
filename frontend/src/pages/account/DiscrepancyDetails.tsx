import { useDiscrepancy } from '../../api/account';
import { describeRequestError } from '../../api/errors';
import { TH_CLASS } from '../../components/Card';
import { formatQuantity } from '../../lib/format';
import type { Assignment } from '../../types/api';

const CLOSED_LABELS: Record<NonNullable<Assignment['closed_reason']>, string> = {
  cleared: 'Cleared',
  superseded: 'Replaced',
  fixed: 'Fixed by a correction',
  resolved: 'Resolved',
};

function signed(value: number): string {
  if (value === 0) return '0';
  return `${value < 0 ? '−' : '+'}${formatQuantity(Math.abs(value))}`;
}

function when(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString() : '—';
}

function HistoryItem({ item }: { item: Assignment }) {
  return (
    <li className="text-slate-700">
      <span className="text-slate-500">{when(item.created_at)}</span> ·{' '}
      {item.kind} of {formatQuantity(item.quantity)} assigned to{' '}
      <span className="font-medium">{item.owner_label}</span> by {item.created_by}
      {item.note && <span className="text-slate-500"> — {item.note}</span>} ·{' '}
      {item.closed_reason
        ? `${CLOSED_LABELS[item.closed_reason]} ${when(item.closed_at)}`
        : 'Open'}
    </li>
  );
}

/** The evidence explaining one symbol's discrepancy, its likely source and assignment history. */
export function DiscrepancyDetails({ symbol }: { symbol: string }) {
  const { data, isPending, isError, error } = useDiscrepancy(symbol, true);

  if (isPending) {
    return (
      <p role="status" aria-live="polite" className="text-sm text-slate-500">
        Loading the details…
      </p>
    );
  }
  if (isError) {
    return (
      <p role="alert" className="text-sm text-red-700">
        Could not load the details: {describeRequestError(error).message}
      </p>
    );
  }

  const attribution = data.attribution;
  return (
    <div data-testid={`discrepancy-${symbol}`} className="flex flex-col gap-3 text-sm">
      {attribution === null ? (
        <p className="text-slate-600">The account now matches Cadence for {symbol}.</p>
      ) : (
        <>
          <p className="text-slate-700">
            <span className="text-slate-500">Likely source: </span>
            <span className="font-medium">
              {attribution.likely_source?.label ?? 'Not determined'}
            </span>
          </p>
          {!attribution.broker_evidence_available && (
            <p className="text-amber-800">
              The broker's order history could not be read; only Cadence's own records are
              shown.
            </p>
          )}
          {attribution.evidence.length === 0 ? (
            <p className="text-slate-500">No evidence found.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full min-w-[560px] border-collapse">
                <thead>
                  <tr className="border-b border-slate-200">
                    <th className={TH_CLASS}>Time</th>
                    <th className={TH_CLASS}>Owner</th>
                    <th className={TH_CLASS}>Evidence</th>
                    <th className={`${TH_CLASS} text-right`}>Effect</th>
                  </tr>
                </thead>
                <tbody>
                  {attribution.evidence.map((e, i) => (
                    <tr key={`${e.kind}-${e.reference ?? i}`} className="border-b border-slate-100">
                      <td className="px-4 py-2 text-slate-500">{when(e.at)}</td>
                      <td className="px-4 py-2 text-slate-700">{e.owner_label ?? '—'}</td>
                      <td className="px-4 py-2 text-slate-700">{e.description}</td>
                      <td className="px-4 py-2 text-right tabular-nums text-slate-700">
                        {signed(e.effect)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
      <div>
        <p className="font-medium text-slate-900">Assignment history</p>
        {data.history.length === 0 ? (
          <p className="text-slate-500">Never assigned.</p>
        ) : (
          <ul className="mt-1 flex flex-col gap-0.5">
            {data.history.map((h) => (
              <HistoryItem key={h.id} item={h} />
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
