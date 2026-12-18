import { useState } from 'react';
import { OWNER_ORDERS_PAGE_SIZE, useOwnerOrders, type OrderOwner } from '../../api/orders';
import { describeRequestError } from '../../api/errors';
import { Pagination } from '../Pagination';
import { OrdersTable } from './OrdersTable';

/** A portfolio's or bot's journaled broker orders, newest first, one page at a time. */
export function OrdersPanel({ owner, ownerId }: { owner: OrderOwner; ownerId: string }) {
  const [page, setPage] = useState(0);
  const { data, isPending, isError, error, refetch } = useOwnerOrders(
    owner,
    ownerId,
    page * OWNER_ORDERS_PAGE_SIZE,
  );
  const orders = data?.items ?? [];
  const total = data?.total ?? 0;
  return (
    <section
      aria-labelledby="orders-panel-title"
      className="rounded-lg border border-slate-200 bg-white shadow-sm"
    >
      <div className="flex items-baseline gap-3 border-b border-slate-200 p-4">
        <h2 id="orders-panel-title" className="text-lg font-semibold text-slate-900">
          Orders
        </h2>
        {total > 0 && <span className="text-sm text-slate-500">{total} total</span>}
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
          <p>Could not load orders.</p>
          <p className="mt-1">{describeRequestError(error).message}</p>
          <button
            type="button"
            onClick={() => void refetch()}
            className="mt-2 rounded border border-red-300 bg-white px-3 py-1 text-sm font-medium text-red-800 hover:bg-red-100"
          >
            Retry
          </button>
        </div>
      )}
      {!isPending && !isError && total === 0 && (
        <p className="p-6 text-slate-500">No orders yet.</p>
      )}
      {!isPending && !isError && total > 0 && (
        <>
          <div className="overflow-x-auto">
            <OrdersTable orders={orders} />
          </div>
          <Pagination
            page={page}
            pageSize={OWNER_ORDERS_PAGE_SIZE}
            total={total}
            onPageChange={setPage}
            label="orders"
          />
        </>
      )}
    </section>
  );
}
