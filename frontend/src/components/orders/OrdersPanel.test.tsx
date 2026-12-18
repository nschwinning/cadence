import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { OrdersPanel } from './OrdersPanel';
import { apiClient } from '../../api/client';
import type { OrderEntry } from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn() },
}));

const mockedGet = vi.mocked(apiClient.get);

function order(overrides: Partial<OrderEntry> = {}): OrderEntry {
  return {
    client_order_id: 'cad-1',
    created_at: '2026-12-10T15:00:00Z',
    ticker: 'MSFT',
    side: 'sell',
    purpose: 'exit',
    quantity: 10,
    filled_quantity: 10,
    booked_quantity: 10,
    filled_price: 410.5,
    broker_status: 'filled',
    state: 'booked',
    drift: false,
    owner_kind: 'bot',
    owner_id: 'b1',
    owner_label: 'Turtle MSFT',
    ...overrides,
  };
}

function renderPanel(owner: 'ai_session' | 'bot' = 'bot', ownerId = 'b1') {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <OrdersPanel owner={owner} ownerId={ownerId} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe('OrdersPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("lists the owner's orders with their state and flags drift", async () => {
    mockedGet.mockResolvedValue({
      data: {
        items: [
          order(),
          order({
            client_order_id: 'cad-2',
            ticker: 'AAPL',
            filled_quantity: 6,
            booked_quantity: 10,
            drift: true,
          }),
          order({
            client_order_id: 'cad-3',
            ticker: 'NVDA',
            filled_quantity: null,
            booked_quantity: null,
            filled_price: null,
            broker_status: null,
            state: 'pending',
          }),
        ],
        total: 3,
      },
    });

    renderPanel('ai_session', 'p1');

    const msft = (await screen.findByRole('cell', { name: 'MSFT' })).closest('tr') as HTMLElement;
    expect(mockedGet).toHaveBeenCalledWith('/api/v1/paper-trading/sessions/p1/orders', {
      params: { limit: 20, offset: 0 },
    });
    expect(screen.getByRole('heading', { name: 'Orders' })).toBeInTheDocument();
    expect(screen.getByText('3 total')).toBeInTheDocument();
    expect(within(msft).getByText('Booked')).toBeInTheDocument();
    expect(within(msft).queryByTestId('order-drift')).not.toBeInTheDocument();
    const aapl = screen.getByRole('cell', { name: 'AAPL' }).closest('tr') as HTMLElement;
    expect(within(aapl).getByTestId('order-drift')).toHaveTextContent(
      'Drift: booked 10, filled 6 (−4)',
    );
    const nvda = screen.getByRole('cell', { name: 'NVDA' }).closest('tr') as HTMLElement;
    expect(within(nvda).getByText('Pending')).toBeInTheDocument();
    expect(screen.queryByRole('columnheader', { name: 'Owner' })).not.toBeInTheDocument();
  });

  it('pages through the orders', async () => {
    mockedGet.mockResolvedValue({
      data: {
        items: Array.from({ length: 20 }, (_, i) => order({ client_order_id: `cad-${i}` })),
        total: 45,
      },
    });
    const user = userEvent.setup();

    renderPanel();

    expect(await screen.findByText('Page 1 of 3')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Next page' }));

    expect(await screen.findByText('Page 2 of 3')).toBeInTheDocument();
    expect(mockedGet).toHaveBeenCalledWith('/api/v1/bots/sessions/b1/orders', {
      params: { limit: 20, offset: 20 },
    });
  });

  it('says when there are no orders yet', async () => {
    mockedGet.mockResolvedValue({ data: { items: [], total: 0 } });

    renderPanel();

    expect(await screen.findByText('No orders yet.')).toBeInTheDocument();
    expect(screen.queryByText(/Page \d/)).not.toBeInTheDocument();
  });

  it('offers a retry when the orders cannot be loaded', async () => {
    mockedGet.mockRejectedValueOnce(new Error('boom'));
    mockedGet.mockResolvedValue({ data: { items: [order()], total: 1 } });
    const user = userEvent.setup();

    renderPanel();

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load orders.');
    await user.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('cell', { name: 'MSFT' })).toBeInTheDocument();
  });
});
