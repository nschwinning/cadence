import type { PortfolioSeriesKey } from '../../types/api';

/** The same names as in the downloaded report. */
export const PORTFOLIO_SERIES_NAMES: Readonly<Record<PortfolioSeriesKey, string>> = {
  main: 'Main',
  broader: 'Broader (20% of the stocks)',
  shorter_lookback: 'Shorter look-back (126 days)',
  without_indicators: 'Without indicators',
  equal_weight: 'Equal weights',
  spy: 'SPY',
  main_10bps: 'Main at 10 bps slippage',
  equal_weight_10bps: 'Equal weights at 10 bps slippage',
};
