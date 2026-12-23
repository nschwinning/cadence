import { expect, it } from 'vitest';
import { makeResult } from './backtestFixtures';
import { buildBacktestValueOption } from './backtestValueOption';

it('draws the preset and both buy-and-hold lines with a gap between the periods', () => {
  const option = buildBacktestValueOption(makeResult());

  expect(option.xAxis).toMatchObject({
    data: ['01.09.2026', '02.09.2026', '', '03.09.2026', '04.09.2026'],
  });
  expect(option.series).toMatchObject([
    { name: 'RSI course', data: [10_100, 11_200, null, 9_900, 9_700] },
    { name: 'Hold these stocks', data: [10_050, 10_800, null, 10_010, 10_200] },
    { name: 'Hold SPY', data: [null, 10_700, null, null, null] },
  ]);
});

it('marks where each period starts', () => {
  const option = buildBacktestValueOption(makeResult());

  expect(option.series).toMatchObject([
    {
      markLine: {
        data: [
          { xAxis: '01.09.2026', label: { formatter: 'Selection period' } },
          { xAxis: '03.09.2026', label: { formatter: 'Test period' } },
        ],
      },
    },
    {},
    {},
  ]);
});
