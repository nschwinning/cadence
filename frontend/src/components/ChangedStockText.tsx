import type { ChangedStock } from '../types/api';

/** A stock an update changes, and why. */
export function ChangedStockText({ stock }: { readonly stock: ChangedStock }) {
  return (
    <>
      <p>
        <span className="font-semibold text-slate-900">{stock.ticker}</span>{' '}
        <span className="text-slate-500">{stock.name}</span>
      </p>
      <p className="mt-1 break-words text-slate-700">{stock.reason}</p>
    </>
  );
}
