import { Link } from 'react-router-dom';
import { formatCurrency } from '../../lib/format';
import type { OrderEntry } from '../../types/api';
import { ORDER_STATE_LABELS, driftText, optionalQuantity, orderTime } from './orderText';

const TH = 'px-4 py-3';
const TD = 'px-4 py-3 text-slate-700';
const NUM = 'px-4 py-3 text-right tabular-nums text-slate-700';

export function ownerPath(ownerKind: string, ownerId: string | null): string | null {
  if (!ownerId) return null;
  if (ownerKind === 'ai_session') return `/portfolios/${ownerId}`;
  if (ownerKind === 'bot') return `/bots/${ownerId}`;
  return null;
}

function OwnerCell({ order }: { order: OrderEntry }) {
  const path = ownerPath(order.owner_kind, order.owner_id);
  return path ? (
    <Link to={path} className="text-emerald-700 hover:underline">
      {order.owner_label}
    </Link>
  ) : (
    <>{order.owner_label}</>
  );
}

/** Journaled orders with requested/filled/booked quantities and a text drift flag. */
export function OrdersTable({
  orders,
  showOwner = false,
}: {
  orders: OrderEntry[];
  showOwner?: boolean;
}) {
  return (
    <table className="w-full min-w-[960px] border-collapse text-sm">
      <thead>
        <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs font-semibold uppercase tracking-wide text-slate-500">
          <th className={TH}>Time</th>
          {showOwner && <th className={TH}>Owner</th>}
          <th className={TH}>Symbol</th>
          <th className={TH}>Side</th>
          <th className={TH}>Purpose</th>
          <th className={`${TH} text-right`}>Requested</th>
          <th className={`${TH} text-right`}>Filled</th>
          <th className={`${TH} text-right`}>Booked</th>
          <th className={`${TH} text-right`}>Price</th>
          <th className={TH}>Status</th>
          <th className={TH}>State</th>
        </tr>
      </thead>
      <tbody>
        {orders.map((o) => {
          const drift = driftText(o);
          return (
            <tr key={o.client_order_id} className="border-b border-slate-100 hover:bg-slate-50">
              <td className="px-4 py-3 text-slate-500">{orderTime(o.created_at)}</td>
              {showOwner && (
                <td className={TD}>
                  <OwnerCell order={o} />
                </td>
              )}
              <td className="px-4 py-3 font-semibold text-slate-900">{o.ticker}</td>
              <td className={`${TD} capitalize`}>{o.side}</td>
              <td className={TD}>{o.purpose}</td>
              <td className={NUM}>{optionalQuantity(o.quantity)}</td>
              <td className={NUM}>{optionalQuantity(o.filled_quantity)}</td>
              <td className={NUM}>{optionalQuantity(o.booked_quantity)}</td>
              <td className={NUM}>
                {o.filled_price === null ? '—' : formatCurrency(o.filled_price)}
              </td>
              <td className={TD}>{o.broker_status ?? '—'}</td>
              <td className={TD}>
                {ORDER_STATE_LABELS[o.state]}
                {drift && (
                  <span
                    data-testid="order-drift"
                    className="mt-0.5 block text-xs font-medium text-amber-800"
                  >
                    Drift: {drift}
                  </span>
                )}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
