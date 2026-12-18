import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiClient } from './client';
import type {
  Account,
  AccountFlattenResponse,
  AccountReconcileResult,
  Assignment,
  AssignmentCreate,
  Discrepancy,
  OrderDisplayState,
  OrderListResponse,
} from '../types/api';

export const ACCOUNT_ORDERS_PAGE_SIZE = 20;

/** Filters of the account orders log; unset fields are unfiltered. */
export interface AccountOrderFilters {
  owner_kind?: 'ai_session' | 'bot' | 'admin';
  owner_id?: string;
  symbol?: string;
  state?: OrderDisplayState;
  drift?: boolean;
}

/** Typed query keys for the signed-in user's brokerage account. */
export const accountKeys = {
  all: ['account'] as const,
  overview: ['account', 'overview'] as const,
  orders: (filters: AccountOrderFilters, offset: number) =>
    ['account', 'orders', filters, offset] as const,
  discrepancy: (symbol: string) => ['account', 'discrepancy', symbol] as const,
};

/** Fetch the live account overview (figures, cash check, open orders, positions). */
export async function getAccount(): Promise<Account> {
  const { data } = await apiClient.get<Account>('/api/v1/account');
  return data;
}

/**
 * Sell the orphan excess for one symbol, or for every orphan when `symbol` is null.
 * Only the symbol is sent: the server recomputes the quantity at execution.
 */
export async function flattenOrphans(symbol: string | null): Promise<AccountFlattenResponse> {
  const { data } = await apiClient.post<AccountFlattenResponse>(
    '/api/v1/account/flatten-orphans',
    { symbol },
  );
  return data;
}

/** Buy back shortfalls/shorts for one symbol, or every eligible one when `symbol` is null. */
export async function restorePositions(symbol: string | null): Promise<AccountFlattenResponse> {
  const { data } = await apiClient.post<AccountFlattenResponse>(
    '/api/v1/account/restore-positions',
    { symbol },
  );
  return data;
}

/** Lower crypto ledgers to the account's holding where only fee residue differs. */
export async function writeOffPositions(symbol: string | null): Promise<AccountFlattenResponse> {
  const { data } = await apiClient.post<AccountFlattenResponse>(
    '/api/v1/account/write-off-positions',
    { symbol },
  );
  return data;
}

/** Resolve unbooked journaled orders now. */
export async function reconcileOrders(): Promise<AccountReconcileResult> {
  const { data } = await apiClient.post<AccountReconcileResult>(
    '/api/v1/account/reconcile-orders',
  );
  return data;
}

/** Fetch one page of every journaled order on the account, newest first. */
export async function listAccountOrders(
  filters: AccountOrderFilters,
  { limit = ACCOUNT_ORDERS_PAGE_SIZE, offset = 0 }: { limit?: number; offset?: number } = {},
): Promise<OrderListResponse> {
  const { data } = await apiClient.get<OrderListResponse>('/api/v1/account/orders', {
    params: { ...filters, limit, offset },
  });
  return data;
}

/** Fetch why one symbol differs between the account and Cadence, plus its assignments. */
export async function getDiscrepancy(symbol: string): Promise<Discrepancy> {
  const { data } = await apiClient.get<Discrepancy>(
    `/api/v1/account/discrepancies/${encodeURIComponent(symbol)}`,
  );
  return data;
}

/** Assign the symbol's current discrepancy to an owner. */
export async function assignDiscrepancy(
  symbol: string,
  payload: AssignmentCreate,
): Promise<Assignment> {
  const { data } = await apiClient.post<Assignment>(
    `/api/v1/account/discrepancies/${encodeURIComponent(symbol)}/assignments`,
    payload,
  );
  return data;
}

/** Clear an open assignment. */
export async function clearAssignment(assignmentId: string): Promise<void> {
  await apiClient.delete(
    `/api/v1/account/discrepancies/assignments/${encodeURIComponent(assignmentId)}`,
  );
}

/** React Query hook for the account overview; `refetch` drives the manual refresh. */
export function useAccount() {
  return useQuery<Account>({
    queryKey: accountKeys.overview,
    queryFn: getAccount,
    refetchInterval: 60_000,
  });
}

function useAccountMutation<TData, TVariables>(
  mutationFn: (variables: TVariables) => Promise<TData>,
) {
  const queryClient = useQueryClient();
  return useMutation<TData, unknown, TVariables>({
    mutationFn,
    onSettled: () => queryClient.invalidateQueries({ queryKey: accountKeys.all }),
  });
}

export function useFlattenOrphans() {
  return useAccountMutation(flattenOrphans);
}

export function useRestorePositions() {
  return useAccountMutation(restorePositions);
}

export function useWriteOffPositions() {
  return useAccountMutation(writeOffPositions);
}

export function useReconcileOrders() {
  return useAccountMutation<AccountReconcileResult, void>(() => reconcileOrders());
}

/** React Query hook for one page of the account orders log. */
export function useAccountOrders(filters: AccountOrderFilters, offset: number) {
  return useQuery<OrderListResponse>({
    queryKey: accountKeys.orders(filters, offset),
    queryFn: () => listAccountOrders(filters, { offset }),
    placeholderData: (prev) => prev,
  });
}

/** React Query hook for one symbol's attribution; fetch only once its details are opened. */
export function useDiscrepancy(symbol: string, enabled: boolean) {
  return useQuery<Discrepancy>({
    queryKey: accountKeys.discrepancy(symbol),
    queryFn: () => getDiscrepancy(symbol),
    enabled,
  });
}

export function useAssignDiscrepancy() {
  return useAccountMutation(
    ({ symbol, payload }: { symbol: string; payload: AssignmentCreate }) =>
      assignDiscrepancy(symbol, payload),
  );
}

export function useClearAssignment() {
  return useAccountMutation(clearAssignment);
}
