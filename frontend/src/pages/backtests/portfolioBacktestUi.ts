import type { PortfolioSeriesKey, UniverseKey } from '../../types/api';

/** The index fund a run on each universe is compared with. */
export const UNIVERSE_FUNDS = {
  sp500: 'SPY',
  sp_midcap_400: 'MDY',
  sp_smallcap_600: 'IJR',
} as const satisfies Record<UniverseKey, string>;

/** The same names as in the downloaded report. */
export const PORTFOLIO_SERIES_NAMES: Readonly<Record<PortfolioSeriesKey, string>> = {
  main: 'Main',
  broader: 'Broader (20% of the stocks)',
  shorter_lookback: 'Shorter look-back (126 days)',
  without_indicators: 'Without indicators',
  equal_weight: 'Equal weights',
  spy: 'SPY',
  mdy: 'MDY',
  ijr: 'IJR',
  main_10bps: 'Main at 10 bps slippage',
  equal_weight_10bps: 'Equal weights at 10 bps slippage',
};
