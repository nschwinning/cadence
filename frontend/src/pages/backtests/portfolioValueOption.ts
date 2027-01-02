import type { EChartsCoreOption } from 'echarts/core';
import { ZOOM_DATA_ZOOM, ZOOM_GRID, ZOOM_TOOLBOX } from '../../components/charts/zoom';
import { formatCurrency, formatTooltipDate } from '../../lib/format';
import type { PortfolioSeries, PortfolioSeriesKey } from '../../types/api';
import { PORTFOLIO_SERIES_NAMES } from './portfolioBacktestUi';

/**
 * The two series at 10 bps slippage are left out: they run too close to their originals
 * to be told apart. The line types keep the colours readable for colour-blind viewers.
 */
const LINES: readonly {
  readonly key: PortfolioSeriesKey;
  readonly color: string;
  readonly type: 'solid' | 'dashed' | 'dotted';
}[] = [
  { key: 'main', color: '#2563eb', type: 'solid' },
  { key: 'broader', color: '#db2777', type: 'solid' },
  { key: 'shorter_lookback', color: '#0891b2', type: 'solid' },
  { key: 'without_indicators', color: '#d97706', type: 'solid' },
  { key: 'equal_weight', color: '#059669', type: 'dashed' },
  // A run has only one of the index funds.
  { key: 'spy', color: '#7c3aed', type: 'dotted' },
  { key: 'mdy', color: '#7c3aed', type: 'dotted' },
  { key: 'ijr', color: '#7c3aed', type: 'dotted' },
];

/** The value of each variant and comparison at each close. */
export function buildPortfolioValueOption(
  series: readonly PortfolioSeries[],
): EChartsCoreOption {
  const lines = LINES.flatMap((line) => {
    const entry = series.find(({ series: key }) => key === line.key);
    return entry ? [{ ...line, values: new Map(entry.daily_values) }] : [];
  });
  const days = [...new Set(lines.flatMap(({ values }) => [...values.keys()]))].sort();

  return {
    grid: { ...ZOOM_GRID, left: 80, top: 72 },
    dataZoom: ZOOM_DATA_ZOOM,
    toolbox: ZOOM_TOOLBOX,
    legend: { top: 0, left: 0, right: 96, itemWidth: 32 },
    tooltip: {
      trigger: 'axis',
      valueFormatter: (value: unknown) => (typeof value === 'number' ? formatCurrency(value) : '—'),
    },
    xAxis: { type: 'category', boundaryGap: false, data: days.map(formatTooltipDate) },
    yAxis: { type: 'value', scale: true },
    series: lines.map(({ key, color, type, values }) => ({
      name: PORTFOLIO_SERIES_NAMES[key],
      type: 'line',
      showSymbol: false,
      connectNulls: false,
      itemStyle: { color },
      lineStyle: { color, type, width: 2 },
      data: days.map((day) => values.get(day) ?? null),
    })),
  };
}
