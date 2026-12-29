import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from './client';
import type { Portfolio, PortfolioCreate } from '../types/api';

/** Typed query keys for portfolio queries. */
export const portfolioKeys = {
  all: ['portfolios'] as const,
  detail: (id: string) => ['portfolios', 'detail', id] as const,
};

/** Archive a portfolio. Rejects with the axios error (404/409). */
export async function archivePortfolio(id: string): Promise<Portfolio> {
  const { data } = await apiClient.post<Portfolio>(
    `/api/v1/portfolios/${encodeURIComponent(id)}/archive`,
    {},
  );
  return data;
}

/** Restore an archived portfolio. Rejects with the axios error (404). */
export async function unarchivePortfolio(id: string): Promise<Portfolio> {
  const { data } = await apiClient.post<Portfolio>(
    `/api/v1/portfolios/${encodeURIComponent(id)}/unarchive`,
    {},
  );
  return data;
}

/**
 * Fetch a single portfolio by id. Rejects with the axios error (404 unknown
 * portfolio) so callers can surface a specific message.
 */
export async function getPortfolio(id: string): Promise<Portfolio> {
  const { data } = await apiClient.get<Portfolio>(
    `/api/v1/portfolios/${encodeURIComponent(id)}`,
  );
  return data;
}

/**
 * Create a portfolio. Resolves to the created portfolio on 201; rejects with the
 * axios error (status 422 validation failure) so callers can surface a message.
 */
export async function createPortfolio(
  body: PortfolioCreate,
): Promise<Portfolio> {
  const { data } = await apiClient.post<Portfolio>('/api/v1/portfolios', body);
  return data;
}

/** React Query hook fetching a single portfolio by id. */
export function usePortfolio(id: string) {
  return useQuery<Portfolio>({
    queryKey: portfolioKeys.detail(id),
    queryFn: () => getPortfolio(id),
    enabled: id.length > 0,
  });
}

/** Mutation creating a portfolio; invalidates the list on success. */
export function useCreatePortfolio() {
  const queryClient = useQueryClient();
  return useMutation<Portfolio, unknown, PortfolioCreate>({
    mutationFn: createPortfolio,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: portfolioKeys.all });
    },
  });
}

/** Mutation archiving a portfolio; invalidates the list on success. */
export function useArchivePortfolio() {
  const queryClient = useQueryClient();
  return useMutation<Portfolio, unknown, string>({
    mutationFn: (id: string) => archivePortfolio(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: portfolioKeys.all });
    },
  });
}

/** Mutation unarchiving a portfolio; invalidates the list on success. */
export function useUnarchivePortfolio() {
  const queryClient = useQueryClient();
  return useMutation<Portfolio, unknown, string>({
    mutationFn: (id: string) => unarchivePortfolio(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: portfolioKeys.all });
    },
  });
}
