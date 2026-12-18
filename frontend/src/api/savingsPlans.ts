import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from './client';
import { invalidateSessionDependents } from './paperTrading';
import type {
  SavingsPlan,
  SavingsPlanInput,
  SavingsPlanPayment,
  SavingsPlanUpdate,
} from '../types/api';

/** Payments shown on the portfolio detail page. */
export const RECENT_PAYMENTS_LIMIT = 10;

// Nested under the session key so `invalidateSessionDependents` refreshes them too.
export const savingsPlanKeys = {
  payments: (sessionId: string, limit = RECENT_PAYMENTS_LIMIT) =>
    ['paper-trading', 'session', sessionId, 'savings-plan', 'payments', limit] as const,
};

function planUrl(sessionId: string): string {
  return `/api/v1/paper-trading/sessions/${encodeURIComponent(sessionId)}/savings-plan`;
}

export async function createSavingsPlan(
  sessionId: string,
  input: SavingsPlanInput,
): Promise<SavingsPlan> {
  const { data } = await apiClient.post<SavingsPlan>(planUrl(sessionId), input);
  return data;
}

export async function updateSavingsPlan(
  sessionId: string,
  update: SavingsPlanUpdate,
): Promise<SavingsPlan> {
  const { data } = await apiClient.put<SavingsPlan>(planUrl(sessionId), update);
  return data;
}

export async function deleteSavingsPlan(sessionId: string): Promise<void> {
  await apiClient.delete(planUrl(sessionId));
}

export async function listSavingsPlanPayments(
  sessionId: string,
  limit = RECENT_PAYMENTS_LIMIT,
): Promise<SavingsPlanPayment[]> {
  const { data } = await apiClient.get<SavingsPlanPayment[]>(
    `${planUrl(sessionId)}/payments`,
    { params: { limit } },
  );
  return data;
}

/** Recent payments of a session's plan, newest first. */
export function useSavingsPlanPayments(sessionId: string, enabled = true) {
  return useQuery({
    queryKey: savingsPlanKeys.payments(sessionId),
    queryFn: () => listSavingsPlanPayments(sessionId),
    enabled: enabled && sessionId !== '',
  });
}

export function useCreateSavingsPlan(sessionId: string) {
  const queryClient = useQueryClient();
  return useMutation<SavingsPlan, unknown, SavingsPlanInput>({
    mutationFn: (input) => createSavingsPlan(sessionId, input),
    onSuccess: () => invalidateSessionDependents(queryClient),
  });
}

/** Replace a plan's terms; also pauses (`active: false`) and resumes it. */
export function useUpdateSavingsPlan(sessionId: string) {
  const queryClient = useQueryClient();
  return useMutation<SavingsPlan, unknown, SavingsPlanUpdate>({
    mutationFn: (update) => updateSavingsPlan(sessionId, update),
    onSuccess: () => invalidateSessionDependents(queryClient),
  });
}

export function useDeleteSavingsPlan(sessionId: string) {
  const queryClient = useQueryClient();
  return useMutation<void, unknown, void>({
    mutationFn: () => deleteSavingsPlan(sessionId),
    onSuccess: () => invalidateSessionDependents(queryClient),
  });
}
