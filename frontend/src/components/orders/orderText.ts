import { formatQuantity } from '../../lib/format';
import type { OrderDisplayState, OrderEntry } from '../../types/api';

export const ORDER_STATE_LABELS: Record<OrderDisplayState, string> = {
  pending: 'Pending',
  booked: 'Booked',
  closed_out: 'Closed out',
};

/** Text flag for an order whose booked quantity differs from its fill, e.g. "booked 10, filled 6 (−4)". */
export function driftText(order: OrderEntry): string | null {
  if (!order.drift) return null;
  const booked = order.booked_quantity ?? 0;
  const filled = order.filled_quantity ?? 0;
  const diff = filled - booked;
  const sign = diff < 0 ? '−' : '+';
  return `booked ${formatQuantity(booked)}, filled ${formatQuantity(filled)} (${sign}${formatQuantity(Math.abs(diff))})`;
}

export function orderTime(iso: string): string {
  return new Date(iso).toLocaleString();
}

export function optionalQuantity(value: number | null): string {
  return value === null ? '—' : formatQuantity(value);
}
