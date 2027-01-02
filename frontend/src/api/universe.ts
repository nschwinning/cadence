import { skipToken, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from './client';
import { assetKeys } from './assets';
import type {
  Universe,
  UniverseKey,
  UniversePreview,
  UniverseState,
  UniverseUpdate,
  UniverseUpdateListResponse,
} from '../types/api';

/** Below `assetKeys.all`, so that adding, deleting or pinning an asset refreshes them. */
const UNIVERSES_KEY = [...assetKeys.all, 'universes'] as const;
const UNIVERSE_STATE_KEY = [...assetKeys.all, 'universe-update'] as const;
const UNIVERSE_PREVIEW_KEY = [...assetKeys.all, 'universe-preview'] as const;

const UNIVERSE_UPDATES_KEY = ['universe-updates'] as const;

/** A preview loads the index lists and prices of many stocks, longer than the shared default. */
export const PREVIEW_REQUEST_TIMEOUT_MS = 60_000;

/** Fetch every universe with its numbers, the S&P 500 first and Crypto last. */
export async function listUniverses(): Promise<readonly Universe[]> {
  const { data } = await apiClient.get<readonly Universe[]>('/api/v1/universes');
  return data;
}

/** Fetch a universe's index, target, current number of stocks and last update. */
export async function getUniverseState(universe: UniverseKey): Promise<UniverseState> {
  const { data } = await apiClient.get<UniverseState>('/api/v1/universe/update', {
    params: { universe },
  });
  return data;
}

/** Fetch what an update with `target` stocks would change now (admin only). */
export async function previewUniverseUpdate({
  universe,
  target,
}: {
  readonly universe: UniverseKey;
  readonly target: number;
}): Promise<UniversePreview> {
  const { data } = await apiClient.get<UniversePreview>('/api/v1/universe/update/preview', {
    params: { universe, target },
    timeout: PREVIEW_REQUEST_TIMEOUT_MS,
  });
  return data;
}

/** Set the target number of stocks; `null` turns updates off (admin only). */
export async function setUniverseTarget({
  universe,
  stocks,
}: {
  readonly universe: UniverseKey;
  readonly stocks: number | null;
}): Promise<UniverseState> {
  const { data } = await apiClient.put<UniverseState>('/api/v1/universe/target', {
    universe,
    stocks,
  });
  return data;
}

/** Fetch the newest `limit` updates of all universes. */
export async function listUniverseUpdates(limit: number): Promise<UniverseUpdateListResponse> {
  const { data } = await apiClient.get<UniverseUpdateListResponse>('/api/v1/universe/updates', {
    params: { limit },
  });
  return data;
}

/** Fetch one update; rejects with the axios error (404) if it does not exist. */
export async function getUniverseUpdate(updateId: string): Promise<UniverseUpdate> {
  const { data } = await apiClient.get<UniverseUpdate>(
    `/api/v1/universe/updates/${encodeURIComponent(updateId)}`,
  );
  return data;
}

export function useUniverses() {
  return useQuery<readonly Universe[]>({ queryKey: UNIVERSES_KEY, queryFn: listUniverses });
}

export function useUniverseState(universe: UniverseKey) {
  return useQuery<UniverseState>({
    queryKey: [...UNIVERSE_STATE_KEY, universe],
    queryFn: () => getUniverseState(universe),
  });
}

/**
 * The preview for `target`, loaded once it is set. Every preview loads the index lists, so
 * it is not repeated when the window gets the focus, and never reused after it was closed.
 */
export function useUniversePreview({
  universe,
  target,
}: {
  readonly universe: UniverseKey;
  readonly target: number | null;
}) {
  return useQuery<UniversePreview>({
    queryKey: [...UNIVERSE_PREVIEW_KEY, universe, target],
    queryFn: target === null ? skipToken : () => previewUniverseUpdate({ universe, target }),
    refetchOnWindowFocus: false,
    gcTime: 0,
  });
}

export function useSetUniverseTarget() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: setUniverseTarget,
    onSuccess: (state) => {
      queryClient.setQueryData([...UNIVERSE_STATE_KEY, state.universe], state);
      void queryClient.invalidateQueries({ queryKey: UNIVERSES_KEY });
    },
  });
}

export function useUniverseUpdates({
  limit,
  enabled,
}: {
  readonly limit: number;
  readonly enabled: boolean;
}) {
  return useQuery<UniverseUpdateListResponse>({
    queryKey: [...UNIVERSE_UPDATES_KEY, 'list', limit],
    queryFn: () => listUniverseUpdates(limit),
    enabled,
  });
}

export function useUniverseUpdate(updateId: string) {
  return useQuery<UniverseUpdate>({
    queryKey: [...UNIVERSE_UPDATES_KEY, 'detail', updateId],
    queryFn: () => getUniverseUpdate(updateId),
  });
}
