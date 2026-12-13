import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from './client';
import { useModels } from './paperTrading';
import type {
  CredentialEntry,
  CredentialProvider,
  CredentialSaveRequest,
  ModelCatalogEntry,
} from '../types/api';

/** Which key set an editor works on: the signed-in user's own, or the platform's. */
export type KeySetScope = 'mine' | 'platform';

const BASE: Record<KeySetScope, string> = {
  mine: '/api/v1/me/credentials',
  platform: '/api/v1/admin/platform-credentials',
};

/** Typed query keys for stored-key queries. */
export const credentialKeys = {
  all: ['credentials'] as const,
  set: (scope: KeySetScope) => ['credentials', scope] as const,
};

/** Fetch one key set: a masked entry per provider (unset ones included). */
export async function listCredentials(scope: KeySetScope): Promise<CredentialEntry[]> {
  const { data } = await apiClient.get<CredentialEntry[]>(BASE[scope]);
  return data;
}

/** Verify and store one provider's keys (rejects with the axios error: 422 / 409). */
export async function saveCredential(
  scope: KeySetScope,
  provider: CredentialProvider,
  body: CredentialSaveRequest,
): Promise<CredentialEntry> {
  const { data } = await apiClient.put<CredentialEntry>(`${BASE[scope]}/${provider}`, body);
  return data;
}

/** Remove one provider's keys (rejects with the axios error: 409 for Alpaca in use). */
export async function removeCredential(
  scope: KeySetScope,
  provider: CredentialProvider,
): Promise<void> {
  await apiClient.delete(`${BASE[scope]}/${provider}`);
}

/** React Query hook for one key set. */
export function useCredentials(scope: KeySetScope, enabled = true) {
  return useQuery<CredentialEntry[]>({
    queryKey: credentialKeys.set(scope),
    queryFn: () => listCredentials(scope),
    enabled,
  });
}

/** Save mutation; refreshes the key set (and anything gated on it) on success. */
export function useSaveCredential(scope: KeySetScope) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (vars: { provider: CredentialProvider; body: CredentialSaveRequest }) =>
      saveCredential(scope, vars.provider, vars.body),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: credentialKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['system'] });
    },
  });
}

/** Remove mutation; refreshes the key set on success. */
export function useRemoveCredential(scope: KeySetScope) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (provider: CredentialProvider) => removeCredential(scope, provider),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: credentialKeys.all });
      void queryClient.invalidateQueries({ queryKey: ['system'] });
    },
  });
}

/** The provider whose key a catalog model needs (`claude-*` → Anthropic). */
export function modelProvider(modelId: string): CredentialProvider {
  return modelId.startsWith('claude') ? 'anthropic' : 'openai';
}

/** The set providers of the user's own key set, or `null` while unknown. */
export function useOwnKeyProviders(): Set<CredentialProvider> | null {
  const { data } = useCredentials('mine');
  if (!Array.isArray(data)) return null;
  return new Set(data.filter((entry) => entry.is_set).map((entry) => entry.provider));
}

/**
 * The model catalog limited to the providers the user has keys for. While the
 * catalog loads this is `null`; while the user's keys are unknown the catalog is
 * returned unfiltered (the server still refuses a run without its key).
 */
export function useUsableModels(): ModelCatalogEntry[] | null {
  const { data: models } = useModels();
  const providers = useOwnKeyProviders();
  if (!Array.isArray(models)) return null;
  if (providers === null) return models.filter((model) => !model.retired);
  return models.filter(
    (model) => !model.retired && providers.has(modelProvider(model.id)),
  );
}
