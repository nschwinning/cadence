import { useQuery } from '@tanstack/react-query';
import { apiClient } from './client';
import type { OrderListResponse } from '../types/api';

export const OWNER_ORDERS_PAGE_SIZE = 20;

export type OrderOwner = 'ai_session' | 'bot';

const OWNER_PATHS: Record<OrderOwner, string> = {
  ai_session: '/api/v1/paper-trading/sessions',
  bot: '/api/v1/bots/sessions',
};

export const orderKeys = {
  all: ['orders'] as const,
  owner: (owner: OrderOwner, ownerId: string, offset: number) =>
    ['orders', owner, ownerId, offset] as const,
};

/** Fetch one page of a portfolio's or bot's journaled orders, newest first. */
export async function listOwnerOrders(
  owner: OrderOwner,
  ownerId: string,
  { limit = OWNER_ORDERS_PAGE_SIZE, offset = 0 }: { limit?: number; offset?: number } = {},
): Promise<OrderListResponse> {
  const { data } = await apiClient.get<OrderListResponse>(
    `${OWNER_PATHS[owner]}/${encodeURIComponent(ownerId)}/orders`,
    { params: { limit, offset } },
  );
  return data;
}

export function useOwnerOrders(owner: OrderOwner, ownerId: string, offset: number) {
  return useQuery<OrderListResponse>({
    queryKey: orderKeys.owner(owner, ownerId, offset),
    queryFn: () => listOwnerOrders(owner, ownerId, { offset }),
    enabled: ownerId.length > 0,
    placeholderData: (prev) => prev,
  });
}
