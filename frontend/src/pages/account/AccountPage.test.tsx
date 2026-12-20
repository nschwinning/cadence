import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router-dom';
import { AccountPage } from './AccountPage';
import { apiClient } from '../../api/client';
import type {
  Account,
  AccountPosition,
  Assignment,
  Discrepancy,
  OrderEntry,
  OrderListResponse,
} from '../../types/api';

vi.mock('../../api/client', () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), delete: vi.fn() },
}));

const roles = vi.hoisted(() => ({ current: new Set(['viewer', 'trader', 'admin']) }));
vi.mock('../../auth/useRoles', () => ({
  useRoles: () => roles.current,
  useHasRole: (role: string) => roles.current.has(role),
}));

const mockedGet = vi.mocked(apiClient.get);
const mockedPost = vi.mocked(apiClient.post);
const mockedDelete = vi.mocked(apiClient.delete);

function position(overrides: Partial<AccountPosition>): AccountPosition {
  return {
    symbol: 'XOM',
    asset_class: 'us_equity',
    broker_quantity: 10,
    cadence_quantity: 0,
    orphan_quantity: 10,
    market_value: 1100,
    status: 'orphan',
    pending_order: false,
    flattenable: true,
    restorable: false,
    restore_quantity: 0,
    write_off_eligible: false,
    write_off_quantity: 0,
    awaiting_booking: false,
    likely_source: null,
    assignment: null,
    ...overrides,
  };
}

function account(overrides: Partial<Account> = {}): Account {
  return {
    broker_available: true,
    reason: null,
    account: { cash: 20000, buying_power: 40000, portfolio_value: 95000, currency: 'USD', cash_buying_power: null },
    cash_check: {
      contributors: [
        { kind: 'portfolio', id: 'p1', label: 'Growth', amount: 9000 },
        { kind: 'orchestrator', id: 'o1', label: 'First Orchestrator', amount: 3500 },
      ],
      committed_total: 12500,
      account_cash: 20000,
      difference: 7500,
      shortfall: false,
      reported_cash: 20000,
      short_proceeds: 0,
    },
    open_orders: [],
    unresolved_orders: [],
    positions: [
      position({}),
      position({
        symbol: 'AAPL',
        broker_quantity: 5,
        cadence_quantity: 5,
        orphan_quantity: 0,
        status: 'matched',
        flattenable: false,
      }),
      position({
        symbol: 'CVX',
        orphan_quantity: 2,
        pending_order: true,
        flattenable: false,
      }),
    ],
    ...overrides,
  };
}

function assignment(overrides: Partial<Assignment> = {}): Assignment {
  return {
    id: 'as-1',
    symbol: 'XOM',
    kind: 'orphan',
    quantity: 10,
    owner_kind: 'bot',
    owner_id: 'b1',
    owner_label: 'Turtle MSFT',
    note: null,
    created_by: 'nils',
    created_at: '2026-12-10T15:00:00Z',
    closed_at: null,
    closed_reason: null,
    changed: false,
    ...overrides,
  };
}

function order(i: number): OrderEntry {
  return {
    client_order_id: `cad-${i}`,
    created_at: '2026-12-10T15:00:00Z',
    ticker: 'MSFT',
    side: 'buy',
    purpose: 'entry',
    quantity: 3,
    filled_quantity: 3,
    booked_quantity: 3,
    filled_price: 410,
    broker_status: 'filled',
    state: 'booked',
    drift: false,
    owner_kind: 'bot',
    owner_id: 'b1',
    owner_label: 'Turtle MSFT',
  };
}

let accountData: Account;
let ordersData: OrderListResponse;
let discrepancyData: Discrepancy;

/** Route every GET the page issues to its fixture. */
function serve(data: Account) {
  accountData = data;
  mockedGet.mockImplementation((url: string) => {
    if (url === '/api/v1/account') return Promise.resolve({ data: accountData });
    if (url === '/api/v1/account/orders') return Promise.resolve({ data: ordersData });
    if (url.startsWith('/api/v1/account/discrepancies/')) {
      return Promise.resolve({ data: discrepancyData });
    }
    if (url === '/api/v1/paper-trading/sessions') {
      return Promise.resolve({
        data: { items: [{ id: 'p1', portfolio_name: 'Value Portfolio', strategy_key: 'value' }], total: 1 },
      });
    }
    if (url === '/api/v1/bots/sessions') {
      return Promise.resolve({ data: { items: [{ id: 'b1', display_name: 'Turtle MSFT' }], total: 1 } });
    }
    return Promise.reject(new Error(`unexpected GET ${url}`));
  });
}

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <AccountPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function rowOf(symbol: string): HTMLElement {
  return screen.getByRole('cell', { name: new RegExp(`^${symbol}`) }).closest('tr') as HTMLElement;
}

describe('AccountPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    roles.current = new Set(['viewer', 'trader', 'admin']);
    ordersData = { items: [], total: 0 };
    discrepancyData = { symbol: 'XOM', attribution: null, assignment: null, history: [] };
  });

  it('shows the account figures and the itemised cash check', async () => {
    serve(account());

    renderPage();

    expect(await screen.findByText('$40,000.00')).toBeInTheDocument(); // buying power
    expect(screen.getByRole('heading', { level: 1, name: 'Account' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Balances' })).toBeInTheDocument();
    expect(screen.getByText('$95,000.00')).toBeInTheDocument();
    expect(screen.getByText('Growth')).toBeInTheDocument();
    expect(screen.getByText('Orchestrator (free capital)')).toBeInTheDocument();
    expect(screen.getByText('$12,500.00')).toBeInTheDocument();
    expect(screen.getByTestId('cash-difference')).toHaveTextContent('$7,500.00');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Platform keys' })).not.toBeInTheDocument();
  });

  it('warns on a cash shortfall', async () => {
    const base = account();
    serve(account({ cash_check: { ...base.cash_check!, difference: -2000, shortfall: true } }));

    renderPage();

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Cadence has committed $2,000.00 more cash than the account holds',
    );
  });

  it('offers Flatten only on flattenable rows and explains the others', async () => {
    serve(account());

    renderPage();
    await screen.findByText('$40,000.00');

    expect(within(rowOf('XOM')).getByRole('button', { name: 'Flatten XOM' })).toBeInTheDocument();
    expect(within(rowOf('AAPL')).getByText('Matched')).toBeInTheDocument();
    expect(within(rowOf('AAPL')).queryByRole('button')).not.toBeInTheDocument();
    expect(within(rowOf('CVX')).getByText('Pending order')).toBeInTheDocument();
    expect(within(rowOf('CVX')).queryByRole('button', { name: /^Flatten/ })).not.toBeInTheDocument();
  });

  it('cancelling the confirmation submits nothing', async () => {
    serve(account());
    const user = userEvent.setup();

    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Flatten XOM' }));
    const dialog = screen.getByRole('dialog', { name: 'Confirm flatten' });
    expect(within(dialog).getByText('XOM')).toBeInTheDocument();
    expect(within(dialog).getByText(/recomputed when the order is placed/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(mockedPost).not.toHaveBeenCalled();
  });

  it('confirming posts only the symbol and shows the outcome', async () => {
    serve(account());
    mockedPost.mockResolvedValue({
      data: {
        outcomes: [
          { symbol: 'XOM', result: 'sold', quantity: 10, order_id: 'o-1', reason: null },
        ],
      },
    });
    const user = userEvent.setup();

    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Flatten XOM' }));
    await user.click(screen.getByRole('button', { name: 'Sell' }));

    expect(mockedPost).toHaveBeenCalledWith('/api/v1/account/flatten-orphans', { symbol: 'XOM' });
    expect(await screen.findByTestId('flatten-outcomes')).toHaveTextContent('XOM: sold 10');
  });

  it('flatten all posts a null symbol and reports skips and failures', async () => {
    serve(account());
    mockedPost.mockResolvedValue({
      data: {
        outcomes: [
          { symbol: 'XOM', result: 'skipped', quantity: null, order_id: null, reason: 'market_closed' },
          { symbol: 'BTC-USD', result: 'failed', quantity: 0.5, order_id: null, reason: 'insufficient qty' },
        ],
      },
    });
    const user = userEvent.setup();

    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Flatten all orphans' }));
    await user.click(screen.getByRole('button', { name: 'Sell' }));

    expect(mockedPost).toHaveBeenCalledWith('/api/v1/account/flatten-orphans', { symbol: null });
    const outcomes = await screen.findByTestId('flatten-outcomes');
    expect(outcomes).toHaveTextContent('XOM: skipped — equity market is closed');
    expect(outcomes).toHaveTextContent('BTC-USD: failed — insufficient qty');
  });

  it('hides Flatten all when nothing is flattenable', async () => {
    serve(account({ positions: [position({ status: 'matched', orphan_quantity: 0, flattenable: false })] }));

    renderPage();
    await screen.findByText('$40,000.00');

    expect(screen.queryByRole('button', { name: 'Flatten all orphans' })).not.toBeInTheDocument();
  });

  it('says the broker is unavailable and shows no figures', async () => {
    serve(
      account({
        broker_available: false,
        reason: 'Alpaca connection error: timed out',
        account: null,
        cash_check: null,
        positions: [],
      }),
    );

    renderPage();

    expect(await screen.findByRole('alert')).toHaveTextContent('Broker unavailable');
    expect(screen.getByRole('alert')).toHaveTextContent('timed out');
    expect(screen.queryByText('Cash check')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Flatten/ })).not.toBeInTheDocument();
  });

  it('restores a short row after confirmation, posting only the symbol', async () => {
    serve(
      account({
        positions: [
          position({
            symbol: 'TSLA',
            broker_quantity: -6,
            cadence_quantity: 4,
            orphan_quantity: 0,
            status: 'short',
            flattenable: false,
            restorable: true,
            restore_quantity: 10,
          }),
        ],
      }),
    );
    mockedPost.mockResolvedValue({
      data: {
        outcomes: [
          { symbol: 'TSLA', result: 'bought', quantity: 10, order_id: 'o-2', reason: null },
        ],
      },
    });
    const user = userEvent.setup();

    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Restore TSLA' }));
    const dialog = screen.getByRole('dialog', { name: 'Confirm restore' });
    expect(within(dialog).getByText('10')).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Buy' }));

    expect(mockedPost).toHaveBeenCalledWith('/api/v1/account/restore-positions', {
      symbol: 'TSLA',
    });
    expect(await screen.findByTestId('flatten-outcomes')).toHaveTextContent('TSLA: bought 10');
  });

  it('restore all posts a null symbol and cancel sends nothing', async () => {
    serve(
      account({
        positions: [
          position({
            symbol: 'NVDA',
            status: 'shortfall',
            flattenable: false,
            restorable: true,
            restore_quantity: 4,
          }),
        ],
      }),
    );
    mockedPost.mockResolvedValue({ data: { outcomes: [] } });
    const user = userEvent.setup();

    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Restore all' }));
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(mockedPost).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: 'Restore all' }));
    await user.click(screen.getByRole('button', { name: 'Buy' }));
    expect(mockedPost).toHaveBeenCalledWith('/api/v1/account/restore-positions', {
      symbol: null,
    });
  });

  it('shows the short-sale proceeds excluded from the cash', async () => {
    const base = account();
    serve(
      account({
        cash_check: {
          ...base.cash_check!,
          reported_cash: 294000,
          short_proceeds: 201000,
          account_cash: 93000,
        },
      }),
    );

    renderPage();

    expect(await screen.findByTestId('short-proceeds')).toHaveTextContent('$201,000.00');
    expect(screen.getByText('$294,000.00')).toBeInTheDocument();
  });

  it('lists unresolved orders and shows the reconcile result', async () => {
    serve(
      account({
        unresolved_orders: [
          {
            client_order_id: 'cad-b-1',
            owner_kind: 'bot',
            owner_label: 'Turtle Breakout (Algo 25) · MSFT',
            ticker: 'MSFT',
            side: 'sell',
            quantity: 5,
            state: 'submitted',
            broker_status: 'submitted',
            error: null,
            created_at: '2026-11-11T14:40:00Z',
          },
        ],
      }),
    );
    mockedPost.mockResolvedValue({ data: { booked: 1, closed: 0, remaining: 0 } });
    const user = userEvent.setup();

    renderPage();
    expect(await screen.findByText('Turtle Breakout (Algo 25) · MSFT')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Reconcile now' }));

    expect(mockedPost).toHaveBeenCalledWith('/api/v1/account/reconcile-orders');
    expect(await screen.findByTestId('reconcile-result')).toHaveTextContent(
      'Reconciled: 1 booked, 0 closed, 0 still open.',
    );
  });

  it('rows that are matched or pending offer no corrective action', async () => {
    serve(account());

    renderPage();
    await screen.findByText('$40,000.00');

    expect(within(rowOf('AAPL')).queryByRole('button')).not.toBeInTheDocument();
    for (const name of [/^Flatten/, /^Restore/, /^Write off/]) {
      expect(within(rowOf('CVX')).queryByRole('button', { name })).not.toBeInTheDocument();
    }
    expect(screen.queryByRole('button', { name: 'Restore all' })).not.toBeInTheDocument();
  });

  it('a row awaiting booking points to Reconcile now and offers no fix', async () => {
    serve(
      account({
        positions: [
          position({
            symbol: 'TMO',
            broker_quantity: 0,
            cadence_quantity: 1.22,
            orphan_quantity: 0,
            status: 'shortfall',
            flattenable: false,
            restorable: false,
            restore_quantity: 1.22,
            awaiting_booking: true,
          }),
        ],
      }),
    );

    renderPage();

    expect(
      within(await screen.findByRole('row', { name: /TMO/ })).getByText(
        'awaiting booking — run Reconcile now',
      ),
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Restore/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Restore all' })).not.toBeInTheDocument();
  });

  it('shows the remainder note when a short cover is still filling', async () => {
    serve(
      account({
        positions: [
          position({
            symbol: 'PSA',
            broker_quantity: -75,
            cadence_quantity: 1,
            orphan_quantity: 0,
            status: 'short',
            flattenable: false,
            restorable: true,
            restore_quantity: 76,
          }),
        ],
      }),
    );
    mockedPost.mockResolvedValue({
      data: {
        outcomes: [
          {
            symbol: 'PSA',
            result: 'bought',
            quantity: 75,
            order_id: 'o-3',
            reason: 'cover of 75 still filling; run Restore again to buy the remaining 1',
          },
        ],
      },
    });
    const user = userEvent.setup();

    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Restore PSA' }));
    await user.click(screen.getByRole('button', { name: 'Buy' }));

    expect(await screen.findByTestId('flatten-outcomes')).toHaveTextContent(
      'PSA: bought 75 — cover of 75 still filling; run Restore again to buy the remaining 1',
    );
  });

  it('labels cash and margin buying power separately', async () => {
    const base = account();
    serve(account({ account: { ...base.account!, buying_power: 325946.55, cash_buying_power: 57899.03 } }));

    renderPage();

    expect(await screen.findByText('Cash buying power')).toBeInTheDocument();
    expect(screen.getByText('Margin buying power')).toBeInTheDocument();
    expect(screen.getByText('$325,946.55')).toBeInTheDocument();
    expect(screen.getByText('$57,899.03')).toBeInTheDocument();
  });

  it('writes off crypto fee residue after confirmation, posting only the symbol', async () => {
    serve(
      account({
        positions: [
          position({
            symbol: 'ADA-USD',
            asset_class: 'crypto',
            broker_quantity: 997.5,
            cadence_quantity: 1000,
            orphan_quantity: 0,
            status: 'shortfall',
            flattenable: false,
            restorable: false,
            write_off_eligible: true,
            write_off_quantity: 2.5,
          }),
        ],
      }),
    );
    mockedPost.mockResolvedValue({
      data: {
        outcomes: [
          { symbol: 'ADA-USD', result: 'written_off', quantity: 2.5, order_id: null, reason: null },
        ],
      },
    });
    const user = userEvent.setup();

    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Write off ADA-USD' }));
    const dialog = screen.getByRole('dialog', { name: 'Confirm write-off' });
    expect(within(dialog).getByText(/No order is sent/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    expect(mockedPost).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: 'Write off all' }));
    await user.click(screen.getByRole('button', { name: 'Write off' }));

    expect(mockedPost).toHaveBeenCalledWith('/api/v1/account/write-off-positions', {
      symbol: null,
    });
    expect(await screen.findByTestId('flatten-outcomes')).toHaveTextContent(
      'ADA-USD: written off 2.5',
    );
  });

  it('explains a crypto order below the minimum', async () => {
    serve(
      account({
        positions: [
          position({
            symbol: 'SOL-USD',
            status: 'shortfall',
            flattenable: false,
            restorable: true,
            restore_quantity: 0.0226,
          }),
        ],
      }),
    );
    mockedPost.mockResolvedValue({
      data: {
        outcomes: [
          { symbol: 'SOL-USD', result: 'skipped', quantity: null, order_id: null, reason: 'below_minimum' },
        ],
      },
    });
    const user = userEvent.setup();

    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Restore SOL-USD' }));
    await user.click(screen.getByRole('button', { name: 'Buy' }));

    expect(await screen.findByTestId('flatten-outcomes')).toHaveTextContent(
      'SOL-USD: skipped — below the $10 minimum for crypto orders',
    );
  });

  it('gives a viewer the details but no corrective or assigning action', async () => {
    roles.current = new Set(['viewer']);
    serve(
      account({
        positions: [
          position({ assignment: assignment() }),
          position({ symbol: 'NVDA', status: 'shortfall', flattenable: false, restorable: true, restore_quantity: 4 }),
        ],
        unresolved_orders: [
          {
            client_order_id: 'cad-b-1',
            owner_kind: 'bot',
            owner_label: 'Turtle MSFT',
            ticker: 'MSFT',
            side: 'sell',
            quantity: 5,
            state: 'submitted',
            broker_status: 'submitted',
            error: null,
            created_at: '2026-11-11T14:40:00Z',
          },
        ],
      }),
    );

    renderPage();
    await screen.findByText('$40,000.00');

    expect(screen.getByRole('button', { name: 'Details XOM' })).toBeInTheDocument();
    expect(screen.getByTestId('assignment-XOM')).toHaveTextContent('Assigned: Turtle MSFT');
    for (const name of [/^Flatten/, /^Restore/, /^Write off/, /^Assign/, /^Clear/, 'Reconcile now']) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    }
  });

  it('opens the evidence, likely source and assignment history for a row', async () => {
    serve(
      account({
        positions: [
          position({
            likely_source: { kind: 'owner', label: 'Value Portfolio', owner_kind: 'ai_session', owner_id: 'p1' },
          }),
        ],
      }),
    );
    discrepancyData = {
      symbol: 'XOM',
      attribution: {
        symbol: 'XOM',
        status: 'orphan',
        broker_quantity: 10,
        cadence_quantity: 0,
        discrepancy: 10,
        evidence: [
          {
            kind: 'fill_drift',
            at: '2026-12-09T15:00:00Z',
            description: 'Sell filled 0 of 10 but was booked in full',
            effect: 10,
            owner_kind: 'ai_session',
            owner_id: 'p1',
            owner_label: 'Value Portfolio',
            reference: 'cad-p-1',
          },
        ],
        likely_source: { kind: 'owner', label: 'Value Portfolio', owner_kind: 'ai_session', owner_id: 'p1' },
        broker_evidence_available: true,
      },
      assignment: null,
      history: [assignment({ closed_reason: 'cleared', closed_at: '2026-12-11T10:00:00Z' })],
    };
    const user = userEvent.setup();

    renderPage();
    const toggle = await screen.findByRole('button', { name: 'Details XOM' });
    expect(within(rowOf('XOM')).getByText('Value Portfolio')).toBeInTheDocument();
    await user.click(toggle);

    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    const details = await screen.findByTestId('discrepancy-XOM');
    expect(mockedGet).toHaveBeenCalledWith('/api/v1/account/discrepancies/XOM');
    expect(details).toHaveTextContent('Likely source: Value Portfolio');
    expect(details).toHaveTextContent('Sell filled 0 of 10 but was booked in full');
    expect(details).toHaveTextContent('+10');
    expect(details).toHaveTextContent('assigned to Turtle MSFT by nils');
    expect(details).toHaveTextContent('Cleared');

    await user.click(toggle);
    expect(screen.queryByTestId('discrepancy-XOM')).not.toBeInTheDocument();
  });

  it('assigns a discrepancy to an owner, preselecting the likely source', async () => {
    serve(
      account({
        positions: [
          position({
            likely_source: { kind: 'owner', label: 'Value Portfolio', owner_kind: 'ai_session', owner_id: 'p1' },
          }),
        ],
      }),
    );
    mockedPost.mockImplementation(() => {
      accountData = account({
        positions: [position({ assignment: assignment({ note: 'Bought by hand' }) })],
      });
      return Promise.resolve({ data: assignment({ note: 'Bought by hand' }) });
    });
    const user = userEvent.setup();

    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Assign XOM' }));
    const dialog = screen.getByRole('dialog', { name: 'Assign XOM' });
    expect(within(dialog).getByText(/no order is sent/)).toBeInTheDocument();
    const owner = await within(dialog).findByRole('option', { name: 'Turtle MSFT' });
    expect(within(dialog).getByLabelText('Owner')).toHaveValue('ai_session:p1');
    await user.selectOptions(within(dialog).getByLabelText('Owner'), owner);
    await user.type(within(dialog).getByLabelText('Note (optional)'), '  Bought by hand ');
    await user.click(within(dialog).getByRole('button', { name: 'Confirm' }));

    expect(mockedPost).toHaveBeenCalledWith('/api/v1/account/discrepancies/XOM/assignments', {
      owner_kind: 'bot',
      owner_id: 'b1',
      note: 'Bought by hand',
    });
    expect(await screen.findByTestId('assignment-XOM')).toHaveTextContent(
      'Assigned: Turtle MSFT · Bought by hand',
    );
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('assigns a discrepancy to outside Cadence without an owner id', async () => {
    serve(account());
    mockedPost.mockResolvedValue({ data: assignment({ owner_kind: 'external', owner_id: null }) });
    const user = userEvent.setup();

    renderPage();
    await user.click(await screen.findByRole('button', { name: 'Assign XOM' }));
    const dialog = screen.getByRole('dialog', { name: 'Assign XOM' });
    expect(within(dialog).getByRole('button', { name: 'Confirm' })).toBeDisabled();
    await user.selectOptions(within(dialog).getByLabelText('Owner'), 'external');
    await user.click(within(dialog).getByRole('button', { name: 'Confirm' }));

    expect(mockedPost).toHaveBeenCalledWith('/api/v1/account/discrepancies/XOM/assignments', {
      owner_kind: 'external',
      owner_id: null,
      note: null,
    });
  });

  it('flags an assignment whose quantity changed and clears it', async () => {
    serve(account({ positions: [position({ assignment: assignment({ changed: true, quantity: 8 }) })] }));
    mockedDelete.mockResolvedValue({ data: null });
    const user = userEvent.setup();

    renderPage();
    expect(await screen.findByTestId('assignment-XOM')).toHaveTextContent(
      'Quantity changed since assigning (8)',
    );
    await user.click(screen.getByRole('button', { name: 'Clear assignment XOM' }));

    expect(mockedDelete).toHaveBeenCalledWith('/api/v1/account/discrepancies/assignments/as-1');
  });

  it('pages the orders log and passes the filters', async () => {
    serve(account());
    ordersData = { items: Array.from({ length: 20 }, (_, i) => order(i)), total: 45 };
    const user = userEvent.setup();

    renderPage();
    expect(await screen.findByText('Page 1 of 3')).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: 'Turtle MSFT' })[0]).toHaveAttribute('href', '/bots/b1');
    await user.click(screen.getByRole('button', { name: 'Next page' }));
    expect(await screen.findByText('Page 2 of 3')).toBeInTheDocument();
    expect(mockedGet).toHaveBeenCalledWith('/api/v1/account/orders', {
      params: { limit: 20, offset: 20 },
    });

    await screen.findByRole('option', { name: 'Turtle MSFT' });
    await user.selectOptions(screen.getByLabelText('Owner'), 'bot:b1');
    await user.type(screen.getByLabelText('Symbol'), 'msft');
    await user.selectOptions(screen.getByLabelText('State'), 'booked');
    await user.click(screen.getByLabelText('Drift only'));

    expect(await screen.findByText('Page 1 of 3')).toBeInTheDocument();
    expect(mockedGet).toHaveBeenCalledWith('/api/v1/account/orders', {
      params: { owner_kind: 'bot', owner_id: 'b1', symbol: 'MSFT', state: 'booked', drift: true, limit: 20, offset: 0 },
    });
  });

  it('filters the orders log to account corrections', async () => {
    serve(account());
    const user = userEvent.setup();

    renderPage();
    expect(await screen.findByText('No orders match these filters.')).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText('Owner'), 'admin');

    expect(mockedGet).toHaveBeenCalledWith('/api/v1/account/orders', {
      params: { owner_kind: 'admin', limit: 20, offset: 0 },
    });
  });
});
