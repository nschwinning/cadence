import type { EChartsCoreOption } from 'echarts/core';
import { ZOOM_DATA_ZOOM, ZOOM_GRID, ZOOM_TOOLBOX } from '../../components/charts/zoom';
import { formatCurrency, formatTooltipDate } from '../../lib/format';
import type { BacktestDailyValue, BacktestResult, BacktestSegmentResult } from '../../types/api';
import { SEGMENT_LABELS } from './backtestUi';

/** An empty category between the periods, so that no line joins them. */
const GAP = '';

type SeriesKey = 'daily_values' | 'equal_weight_values' | 'market_values';

const LINES: readonly {
  readonly key: SeriesKey;
  readonly name: (presetName: string) => string;
  readonly color: string;
  readonly type: 'solid' | 'dashed';
}[] = [
  { key: 'daily_values', name: (presetName) => presetName, color: '#2563eb', type: 'solid' },
  { key: 'equal_weight_values', name: () => 'Hold these stocks', color: '#d97706', type: 'solid' },
  { key: 'market_values', name: () => 'Hold SPY', color: '#059669', type: 'dashed' },
];

function segmentDays(segment: BacktestSegmentResult): readonly string[] {
  const days = LINES.flatMap(({ key }) => segment[key].map(([day]) => day));
  return [...new Set(days)].sort();
}

function valuesOn(
  days: readonly string[],
  values: readonly BacktestDailyValue[],
): readonly (number | null)[] {
  const byDay = new Map(values);
  return days.map((day) => byDay.get(day) ?? null);
}

/**
 * The account's value per day beside both ways of holding. Both periods share the axis,
 * but each starts again with the full capital, so a gap separates them.
 */
export function buildBacktestValueOption(result: BacktestResult): EChartsCoreOption {
  const periods = result.segments
    .map((segment) => ({ segment, days: segmentDays(segment) }))
    .filter(({ days }) => days.length > 0);
  const categories = periods.flatMap(({ days }, index) => (index === 0 ? days : [GAP, ...days]));

  return {
    grid: { ...ZOOM_GRID, top: 64 },
    dataZoom: ZOOM_DATA_ZOOM,
    toolbox: ZOOM_TOOLBOX,
    legend: { top: 0, left: 0 },
    tooltip: {
      trigger: 'axis',
      valueFormatter: (value: unknown) => (typeof value === 'number' ? formatCurrency(value) : '—'),
    },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: categories.map((day) => (day === GAP ? GAP : formatTooltipDate(day))),
    },
    yAxis: { type: 'value', scale: true },
    series: LINES.map(({ key, name, color, type }, lineIndex) => ({
      name: name(result.preset_name),
      type: 'line',
      showSymbol: false,
      connectNulls: false,
      itemStyle: { color },
      lineStyle: { color, type, width: 2 },
      data: periods.flatMap(({ segment, days }, index) => {
        const values = valuesOn(days, segment[key]);
        return index === 0 ? values : [null, ...values];
      }),
      ...(lineIndex === 0
        ? {
            markLine: {
              symbol: 'none',
              silent: true,
              lineStyle: { color: '#94a3b8', type: 'solid', width: 1 },
              label: { position: 'end', align: 'left', color: '#475569' },
              data: periods.map(({ segment, days }) => ({
                xAxis: formatTooltipDate(days[0] ?? GAP),
                label: { formatter: SEGMENT_LABELS[segment.segment] },
              })),
            },
          }
        : {}),
    })),
  };
}
