import { describe, it, expect, vi, beforeEach } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { createElement, type ReactNode } from 'react';
import { apiClient } from './client';
import { paperTradingKeys } from './paperTrading';
import {
  savingsPlanKeys,
  useCreateSavingsPlan,
  useDeleteSavingsPlan,
  useSavingsPlanPayments,
  useUpdateSavingsPlan,
} from './savingsPlans';
import type { SavingsPlan, SavingsPlanPayment } from '../types/api';

vi.mock('./client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);
const mockedPut = vi.mocked(apiClient.put);
const mockedDelete = vi.mocked(apiClient.delete);

const URL = '/api/v1/paper-trading/sessions/sess-1/savings-plan';

const PLAN: SavingsPlan = {
  id: 'plan-1',
  session_id: 'sess-1',
  amount: 50,
  frequency: 'monthly',
  weekday: null,
  day_of_month: 1,
  active: true,
  next_payment_date: '2027-01-01',
  created_at: '2026-12-17T00:00:00Z',
  updated_at: '2026-12-17T00:00:00Z',
};

function setup() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const invalidate = vi.spyOn(queryClient, 'invalidateQueries');
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client: queryClient }, children);
  return { invalidate, wrapper };
}

beforeEach(() => vi.clearAllMocks());

describe('savings plan client', () => {
  it('nests the payments key under the session so session refreshes reach it', () => {
    expect(savingsPlanKeys.payments('sess-1').slice(0, 3)).toEqual([
      ...paperTradingKeys.all,
      'session',
      'sess-1',
    ]);
  });

  it('lists recent payments with a limit', async () => {
    const payments: SavingsPlanPayment[] = [
      {
        id: 'p1',
        session_id: 'sess-1',
        payment_date: '2026-12-01',
        amount: 50,
        outcome: 'booked',
        created_at: '2026-12-01T14:00:00Z',
      },
    ];
    mockedGet.mockResolvedValue({ data: payments });
    const { wrapper } = setup();

    const { result } = renderHook(() => useSavingsPlanPayments('sess-1'), { wrapper });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockedGet).toHaveBeenCalledWith(`${URL}/payments`, { params: { limit: 10 } });
    expect(result.current.data).toEqual(payments);
  });

  it('creates a plan and refreshes the session views', async () => {
    mockedPost.mockResolvedValue({ data: PLAN });
    const { invalidate, wrapper } = setup();

    const { result } = renderHook(() => useCreateSavingsPlan('sess-1'), { wrapper });
    result.current.mutate({ amount: 50, frequency: 'monthly', day_of_month: 1 });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockedPost).toHaveBeenCalledWith(URL, {
      amount: 50,
      frequency: 'monthly',
      day_of_month: 1,
    });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: paperTradingKeys.all });
  });

  it('updates (pauses) a plan and refreshes the session views', async () => {
    mockedPut.mockResolvedValue({ data: { ...PLAN, active: false } });
    const { invalidate, wrapper } = setup();

    const { result } = renderHook(() => useUpdateSavingsPlan('sess-1'), { wrapper });
    result.current.mutate({ amount: 50, frequency: 'monthly', day_of_month: 1, active: false });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockedPut).toHaveBeenCalledWith(URL, {
      amount: 50,
      frequency: 'monthly',
      day_of_month: 1,
      active: false,
    });
    expect(invalidate).toHaveBeenCalledWith({ queryKey: paperTradingKeys.all });
  });

  it('deletes a plan and refreshes the session views', async () => {
    mockedDelete.mockResolvedValue({ data: undefined });
    const { invalidate, wrapper } = setup();

    const { result } = renderHook(() => useDeleteSavingsPlan('sess-1'), { wrapper });
    result.current.mutate();

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(mockedDelete).toHaveBeenCalledWith(URL);
    expect(invalidate).toHaveBeenCalledWith({ queryKey: paperTradingKeys.all });
  });
});
