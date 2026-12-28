import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from './client';
import { assetKeys } from './assets';
import type { WatchlistState } from '../types/api';

/** Below `assetKeys.all`, so that adding or deleting an asset refreshes the sizes too. */
const WATCHLIST_STATE_KEY = [...assetKeys.all, 'watchlist-update'] as const;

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
