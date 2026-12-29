import { skipToken, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from './client';
import { assetKeys } from './assets';
import type {
  UniversePreview,
  UniverseState,
  UniverseUpdate,
  UniverseUpdateListResponse,
} from '../types/api';

/** Below `assetKeys.all`, so that adding, deleting or pinning an asset refreshes both. */
const UNIVERSE_STATE_KEY = [...assetKeys.all, 'universe-update'] as const;
const UNIVERSE_PREVIEW_KEY = [...assetKeys.all, 'universe-preview'] as const;

const UNIVERSE_UPDATES_KEY = ['universe-updates'] as const;

/** Fetch the baseline index, the target, the current number of stocks and the last update. */
export async function getUniverseState(): Promise<UniverseState> {
  const { data } = await apiClient.get<UniverseState>('/api/v1/universe/update');
  return data;
}

/** Fetch what an update with `target` stocks would change now (admin only). */
export async function previewUniverseUpdate(target: number): Promise<UniversePreview> {
  const { data } = await apiClient.get<UniversePreview>('/api/v1/universe/update/preview', {
    params: { target },
  });
  return data;
}

/** Set the target number of stocks; `null` turns updates off (admin only). */
export async function setUniverseTarget(stocks: number | null): Promise<UniverseState> {
  const { data } = await apiClient.put<UniverseState>('/api/v1/universe/target', { stocks });
  return data;
}

/** Fetch the newest `limit` updates. */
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

export function useUniverseState() {
  return useQuery<UniverseState>({ queryKey: UNIVERSE_STATE_KEY, queryFn: getUniverseState });
}

/**
 * The preview for `target`, loaded once it is set. Every preview loads both index lists, so
 * it is not repeated when the window gets the focus, and never reused after it was closed.
 */
export function useUniversePreview(target: number | null) {
  return useQuery<UniversePreview>({
    queryKey: [...UNIVERSE_PREVIEW_KEY, target],
    queryFn: target === null ? skipToken : () => previewUniverseUpdate(target),
    refetchOnWindowFocus: false,
    gcTime: 0,
  });
}

export function useSetUniverseTarget() {
  const queryClient = useQueryClient();
  return useMutation<UniverseState, unknown, number | null>({
    mutationFn: setUniverseTarget,
    onSuccess: (state) => queryClient.setQueryData(UNIVERSE_STATE_KEY, state),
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
