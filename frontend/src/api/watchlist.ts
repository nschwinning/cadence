import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from './client';
import { assetKeys } from './assets';
import type {
  WatchlistState,
  WatchlistUpdate,
  WatchlistUpdateListResponse,
} from '../types/api';

/** Below `assetKeys.all`, so that adding or deleting an asset refreshes the sizes too. */
const WATCHLIST_STATE_KEY = [...assetKeys.all, 'watchlist-update'] as const;

const WATCHLIST_UPDATES_KEY = ['watchlist-updates'] as const;

/** Fetch the watchlist's target size, current size and last automatic update. */
export async function getWatchlistState(): Promise<WatchlistState> {
  const { data } = await apiClient.get<WatchlistState>('/api/v1/watchlist/update');
  return data;
}

/** Set the target size in percent of the universe; `null` turns updates off (admin only). */
export async function setWatchlistTarget(percent: number | null): Promise<WatchlistState> {
  const { data } = await apiClient.put<WatchlistState>('/api/v1/watchlist/target', { percent });
  return data;
}

/** Fetch the newest `limit` updates. */
export async function listWatchlistUpdates(limit: number): Promise<WatchlistUpdateListResponse> {
  const { data } = await apiClient.get<WatchlistUpdateListResponse>('/api/v1/watchlist/updates', {
    params: { limit },
  });
  return data;
}

/** Fetch one update; rejects with the axios error (404) if it does not exist. */
export async function getWatchlistUpdate(updateId: string): Promise<WatchlistUpdate> {
  const { data } = await apiClient.get<WatchlistUpdate>(
    `/api/v1/watchlist/updates/${encodeURIComponent(updateId)}`,
  );
  return data;
}

export function useWatchlistUpdates({
  limit,
  enabled,
}: {
  readonly limit: number;
  readonly enabled: boolean;
}) {
  return useQuery<WatchlistUpdateListResponse>({
    queryKey: [...WATCHLIST_UPDATES_KEY, 'list', limit],
    queryFn: () => listWatchlistUpdates(limit),
    enabled,
  });
}

export function useWatchlistUpdate(updateId: string) {
  return useQuery<WatchlistUpdate>({
    queryKey: [...WATCHLIST_UPDATES_KEY, 'detail', updateId],
    queryFn: () => getWatchlistUpdate(updateId),
  });
}

export function useWatchlistState() {
  return useQuery<WatchlistState>({ queryKey: WATCHLIST_STATE_KEY, queryFn: getWatchlistState });
}

export function useSetWatchlistTarget() {
  const queryClient = useQueryClient();
  return useMutation<WatchlistState, unknown, number | null>({
    mutationFn: setWatchlistTarget,
    onSuccess: (state) => queryClient.setQueryData(WATCHLIST_STATE_KEY, state),
  });
}
