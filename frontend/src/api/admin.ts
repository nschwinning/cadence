import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from './client';
import { dashboardKeys } from './dashboard';
import type { AdminSettings } from '../types/api';

/** Typed query keys for the platform administration. */
export const adminKeys = {
  all: ['admin'] as const,
  settings: ['admin', 'settings'] as const,
};

/** Fetch the platform settings (admin only). */
export async function getAdminSettings(): Promise<AdminSettings> {
  const { data } = await apiClient.get<AdminSettings>('/api/v1/admin/settings');
  return data;
}

/** Set the recommender model; the server accepts non-retired catalog models only. */
export async function setRecommenderModel(model: string): Promise<AdminSettings> {
  const { data } = await apiClient.put<AdminSettings>(
    '/api/v1/admin/settings/recommender-model',
    { model },
  );
  return data;
}

/** React Query hook for the platform settings; enable only for admins. */
export function useAdminSettings(enabled = true) {
  return useQuery<AdminSettings>({
    queryKey: adminKeys.settings,
    queryFn: getAdminSettings,
    enabled,
  });
}

/** Mutation changing the recommender model; refreshes settings and dashboard health. */
export function useSetRecommenderModel() {
  const queryClient = useQueryClient();
  return useMutation<AdminSettings, unknown, string>({
    mutationFn: setRecommenderModel,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: adminKeys.settings });
      queryClient.invalidateQueries({ queryKey: dashboardKeys.all });
    },
  });
}
