import { useState } from 'react';
import {
  ACCOUNT_ORDERS_PAGE_SIZE,
  useAccountOrders,
  type AccountOrderFilters,
} from '../../api/account';
import { describeRequestError } from '../../api/errors';
import { Card } from '../../components/Card';
import { Pagination } from '../../components/Pagination';
import { OrdersTable } from '../../components/orders/OrdersTable';
import { ORDER_STATE_LABELS } from '../../components/orders/orderText';
import type { OrderDisplayState } from '../../types/api';
import { useOwnOwners } from './useOwnOwners';

const CORRECTIONS = 'admin';
const INPUT_CLASS =
  'rounded border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900';

function ownerFilter(value: string): Pick<AccountOrderFilters, 'owner_kind' | 'owner_id'> {
  if (value === '') return {};
  if (value === CORRECTIONS) return { owner_kind: 'admin' };
  const [kind, id] = value.split(':');
  return { owner_kind: kind as 'ai_session' | 'bot', owner_id: id };
}

/** Every journaled order on the account, filterable by owner, symbol, state and drift. */
export function OrdersLogCard() {
  const { portfolios, bots } = useOwnOwners();
  const [owner, setOwner] = useState('');
  const [symbol, setSymbol] = useState('');
  const [state, setState] = useState<OrderDisplayState | ''>('');
  const [driftOnly, setDriftOnly] = useState(false);
  const [page, setPage] = useState(0);

  const filters: AccountOrderFilters = {
    ...ownerFilter(owner),
    ...(symbol.trim() ? { symbol: symbol.trim().toUpperCase() } : {}),
    ...(state ? { state } : {}),
    ...(driftOnly ? { drift: true } : {}),
  };
  const { data, isPending, isError, error } = useAccountOrders(
    filters,
    page * ACCOUNT_ORDERS_PAGE_SIZE,
  );
  const total = data?.total ?? 0;
  const refilter = <T,>(set: (value: T) => void) => (value: T) => {
    set(value);
    setPage(0);
  };

  return (
    <Card title="Orders log">
      <div className="flex flex-wrap items-end gap-3 p-4">
        <label className="flex flex-col gap-1 text-sm text-slate-600">
          Owner
          <select
            className={INPUT_CLASS}
            value={owner}
            onChange={(e) => refilter(setOwner)(e.target.value)}
          >
            <option value="">All owners</option>
            {portfolios.map((o) => (
              <option key={o.id} value={`ai_session:${o.id}`}>
                {o.label}
              </option>
            ))}
            {bots.map((o) => (
              <option key={o.id} value={`bot:${o.id}`}>
                {o.label}
              </option>
            ))}
            <option value={CORRECTIONS}>Account corrections</option>
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm text-slate-600">
          Symbol
          <input
            className={`${INPUT_CLASS} w-28`}
            value={symbol}
            onChange={(e) => refilter(setSymbol)(e.target.value)}
          />
        </label>
        <label className="flex flex-col gap-1 text-sm text-slate-600">
          State
          <select
            className={INPUT_CLASS}
            value={state}
            onChange={(e) => refilter(setState)(e.target.value as OrderDisplayState | '')}
          >
            <option value="">All states</option>
            {(Object.keys(ORDER_STATE_LABELS) as OrderDisplayState[]).map((s) => (
              <option key={s} value={s}>
                {ORDER_STATE_LABELS[s]}
              </option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2 pb-1.5 text-sm text-slate-600">
          <input
            type="checkbox"
            checked={driftOnly}
            onChange={(e) => refilter(setDriftOnly)(e.target.checked)}
          />
          Drift only
        </label>
      </div>
      {isPending && (
        <p role="status" aria-live="polite" className="px-4 pb-4 text-sm text-slate-500">
          Loading orders…
        </p>
      )}
      {isError && (
        <p role="alert" className="px-4 pb-4 text-sm text-red-700">
          Could not load orders: {describeRequestError(error).message}
        </p>
      )}
      {data && total === 0 && (
        <p className="px-4 pb-4 text-sm text-slate-500">No orders match these filters.</p>
      )}
      {data && total > 0 && (
        <>
          <div className="overflow-x-auto">
            <OrdersTable orders={data.items} showOwner />
          </div>
          <Pagination
            page={page}
            pageSize={ACCOUNT_ORDERS_PAGE_SIZE}
            total={total}
            onPageChange={setPage}
            label="orders"
          />
        </>
      )}
    </Card>
  );
}
