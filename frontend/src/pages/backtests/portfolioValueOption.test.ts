import { expect, it } from 'vitest';
import { makePortfolioRun } from './backtestFixtures';
import { buildPortfolioValueOption } from './portfolioValueOption';

it('draws the four variants, equal weights and SPY on shared days', () => {
  const option = buildPortfolioValueOption(makePortfolioRun().result?.series ?? []);

  expect(option.xAxis).toMatchObject({ data: ['18.12.2026', '21.12.2026'] });
  expect(option.series).toMatchObject([
    { name: 'Main', data: [18_900, 19_000] },
    { name: 'Broader (20% of the stocks)', data: [17_900, 18_000] },
    { name: 'Shorter look-back (126 days)', data: [15_900, 16_000] },
    { name: 'Without indicators', data: [21_900, 22_000] },
    { name: 'Equal weights', data: [16_900, 17_000] },
    { name: 'SPY', data: [null, 20_000] },
  ]);
});
