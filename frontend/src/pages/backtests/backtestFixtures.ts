// Shared test data: one run of one preset on three bar sizes.
import type {
  BacktestCombination,
  BacktestFigures,
  BacktestOptions,
  BacktestResult,
  BacktestRun,
  BacktestRunSummary,
  BacktestTrade,
} from '../../types/api';

export function makeFigures(overrides: Partial<BacktestFigures> = {}): BacktestFigures {
  return {
    id: 'result-selection',
    total_return: 0.12,
    max_drawdown: 0.05,
    closed_trades: 40,
    winner_share: 0.55,
    average_trade_bps: 21.5,
    profit_factor: 1.4,
    median_holding_seconds: 7_200,
    time_invested_share: 0.6,
    total_cost: 31.2,
    open_positions: 1,
    drawdown_stopped_at: null,
    ...overrides,
  };
}

export function makeCombination(
  overrides: Partial<BacktestCombination> = {},
): BacktestCombination {
  return {
    preset_key: 'rsi_course',
    preset_name: 'RSI course',
    bar_size: '1Hour',
    selection: makeFigures(),
    test: makeFigures({ id: 'result-test', total_return: -0.03 }),
    selection_excess: 0.04,
    test_excess: -0.05,
    ...overrides,
  };
}

export function makeRunSummary(
  overrides: Partial<BacktestRunSummary> = {},
): BacktestRunSummary {
  return {
    id: '0a1b2c3d-0000-4000-8000-000000000000',
    owner_user_id: 'user-1',
    owner: 'alice',
    status: 'succeeded',
    step: null,
    combinations_done: 3,
    combinations_total: 3,
    error: null,
    created_at: '2026-12-22T15:00:00Z',
    started_at: '2026-12-22T15:00:01Z',
    finished_at: '2026-12-22T15:04:00Z',
    start: '2025-12-22',
    end: '2026-12-21',
    bar_sizes: ['5Min', '1Hour', '1Day'],
    stock_count: 2,
    preset_names: ['RSI course'],
    best: makeCombination(),
    ...overrides,
  };
}

export function makeRun(overrides: Partial<BacktestRun> = {}): BacktestRun {
  return {
    ...makeRunSummary(),
    settings: {
      stocks: [{ ticker: 'AAPL' }, { ticker: 'MSFT' }],
      test_share: 0.3,
      initial_capital: 10_000,
      costs: { fee_bps: 0, slippage_bps: 3 },
      feed: 'iex',
    },
    segments: [
      { segment: 'selection', first_day: '2025-12-22', last_day: '2026-09-03' },
      { segment: 'test', first_day: '2026-09-04', last_day: '2026-12-21' },
    ],
    coverage: [],
    comparisons: [
      {
        bar_size: '1Hour',
        segment: 'selection',
        equal_weight: { total_return: 0.08, max_drawdown: 0.1 },
        market: { total_return: 0.07, max_drawdown: 0.09 },
      },
      {
        bar_size: '1Hour',
        segment: 'test',
        equal_weight: { total_return: 0.02, max_drawdown: 0.04 },
        market: null,
      },
    ],
    combinations: [
      makeCombination(),
      makeCombination({
        bar_size: '1Day',
        selection: makeFigures({ id: 'day-selection', total_return: 0.05 }),
        test: makeFigures({ id: 'day-test', total_return: 0.01 }),
      }),
      makeCombination({
        bar_size: '5Min',
        selection: makeFigures({ id: 'five-selection', total_return: -0.2 }),
        test: makeFigures({ id: 'five-test', total_return: -0.1 }),
      }),
    ],
    limits: ['Only today’s stock list is tested.'],
    ...overrides,
  };
}

export const OPTIONS: BacktestOptions = {
  start: '2025-12-22',
  end: '2026-12-21',
  initial_capital: 10_000,
  test_share: 0.3,
  fee_bps: 0,
  slippage_bps: 3,
  feed: 'iex',
  earliest_start: '2016-01-01',
  max_bar_evaluations: 60_000_000,
  bars_per_day: { '5Min': 78, '1Hour': 7, '1Day': 1 },
};

export function makeResult(): BacktestResult {
  return {
    run_id: '0a1b2c3d-0000-4000-8000-000000000000',
    preset_key: 'rsi_course',
    preset_name: 'RSI course',
    bar_size: '1Hour',
    initial_capital: 10_000,
    segments: [
      {
        segment: 'selection',
        first_day: '2026-09-01',
        last_day: '2026-09-02',
        figures: makeFigures(),
        excess: 0.04,
        comparison: {
          bar_size: '1Hour',
          segment: 'selection',
          equal_weight: { total_return: 0.08, max_drawdown: 0.1 },
          market: { total_return: 0.07, max_drawdown: 0.09 },
        },
        daily_values: [
          ['2026-09-01', 10_100],
          ['2026-09-02', 11_200],
        ],
        equal_weight_values: [
          ['2026-09-01', 10_050],
          ['2026-09-02', 10_800],
        ],
        market_values: [['2026-09-02', 10_700]],
        stocks: [
          { ticker: 'AAPL', closed_trades: 25, winners: 15, profit: 900 },
          { ticker: 'MSFT', closed_trades: 15, winners: 7, profit: 300 },
        ],
      },
      {
        segment: 'test',
        first_day: '2026-09-03',
        last_day: '2026-09-04',
        figures: makeFigures({ id: 'result-test', total_return: -0.03 }),
        excess: -0.05,
        comparison: {
          bar_size: '1Hour',
          segment: 'test',
          equal_weight: { total_return: 0.02, max_drawdown: 0.04 },
          market: null,
        },
        daily_values: [
          ['2026-09-03', 9_900],
          ['2026-09-04', 9_700],
        ],
        equal_weight_values: [
          ['2026-09-03', 10_010],
          ['2026-09-04', 10_200],
        ],
        market_values: [],
        stocks: [{ ticker: 'AAPL', closed_trades: 4, winners: 1, profit: -300 }],
      },
    ],
  };
}

export function makeTrade(overrides: Partial<BacktestTrade> = {}): BacktestTrade {
  return {
    id: 1,
    ticker: 'AAPL',
    quantity: 5,
    entry_at: '2026-09-01T14:00:00Z',
    entry_price: 200,
    entry_reason: 'RSI below 30',
    exit_at: '2026-09-02T15:00:00Z',
    exit_price: 210,
    exit_reason: 'Take-profit reached',
    cost: 0.6,
    profit: 49.4,
    ...overrides,
  };
}
