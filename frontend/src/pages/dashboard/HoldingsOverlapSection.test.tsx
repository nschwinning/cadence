import { describe, it, expect } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { HoldingsOverlapSection } from './HoldingsOverlapSection';
import { makeHoldingsOverlap } from './fixtures';
import type { DashboardHoldingsOverlap } from '../../types/api';

function renderSection(data: DashboardHoldingsOverlap) {
  return render(
    <MemoryRouter>
      <HoldingsOverlapSection data={data} />
    </MemoryRouter>,
  );
}

describe('HoldingsOverlapSection', () => {
  it('renders pairs in server order with percentages and shared names', () => {
    renderSection(makeHoldingsOverlap());
    const rows = screen.getAllByTestId('overlap-pair');
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent('82%');
    expect(rows[0]).toHaveTextContent('3 shared names: AAPL, MSFT, NVDA');
    expect(rows[1]).toHaveTextContent('25%');
    expect(rows[1]).toHaveTextContent('1 shared name: AAPL');
    expect(rows[2]).toHaveTextContent('0%');
    expect(rows[2]).toHaveTextContent('No shared names');
  });

  it('links both portfolio names to their portfolio pages', () => {
    renderSection(makeHoldingsOverlap());
    const [first] = screen.getAllByTestId('overlap-pair');
    const links = within(first).getAllByRole('link');
    expect(links.map((l) => l.textContent)).toEqual(['Portfolio A', 'Portfolio B']);
    expect(links.map((l) => l.getAttribute('href'))).toEqual([
      '/portfolios/a',
      '/portfolios/b',
    ]);
  });

  it('renders the most commonly held names with holder counts and USD values', () => {
    renderSection(makeHoldingsOverlap());
    const rows = screen.getAllByTestId('common-holding');
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent('AAPL');
    expect(rows[0]).toHaveTextContent('3');
    expect(rows[0]).toHaveTextContent('$12,345.50');
    expect(rows[1]).toHaveTextContent('MSFT');
    expect(rows[1]).toHaveTextContent('$8,000.00');
  });

  it('shows the empty state with fewer than two invested portfolios', () => {
    renderSection(
      makeHoldingsOverlap({
        portfolio_count: 2,
        invested_portfolio_count: 1,
        pairs: [],
        common_holdings: [],
      }),
    );
    expect(screen.getByTestId('holdings-overlap-empty')).toHaveTextContent(
      'Overlap needs at least two AI portfolios with positions.',
    );
    expect(screen.queryByTestId('overlap-pair')).not.toBeInTheDocument();
  });
});
