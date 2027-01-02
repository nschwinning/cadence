import { describe, it, expect } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { UniverseSection } from './UniverseSection';
import { makeOverview } from './fixtures';
import type { DashboardUniverseBalance } from '../../types/api';

describe('UniverseSection', () => {
  it('renders the balance summary and best/worst performers', () => {
    const o = makeOverview();
    render(
      <MemoryRouter>
        <UniverseSection
          balances={o.universe_balances}
          performers={o.universe_performers}
          range="1M"
        />
      </MemoryRouter>,
    );
    expect(screen.getByText('Eligible assets')).toBeInTheDocument();
    expect(screen.getByText('90')).toBeInTheDocument();
    expect(screen.getByText('Sectors covered')).toBeInTheDocument();

    expect(screen.getByText('Top performers')).toBeInTheDocument();
    expect(screen.getByText('Worst performers')).toBeInTheDocument();
    // TECH is best, FIN is worst — each ticker appears once.
    expect(screen.getByText('TECH')).toBeInTheDocument();
    expect(screen.getByText('FIN')).toBeInTheDocument();
  });

  it('shows a named balance summary for each universe', () => {
    const overview = makeOverview();
    const balances: DashboardUniverseBalance[] = [
      ...overview.universe_balances,
      {
        universe: 'sp_midcap_400',
        name: 'S&P MidCap 400',
        total: 75,
        eligible: 72,
        ineligible: 3,
        sectors_count: 11,
        top_sector_key: 'industrials',
        top_sector_share: 0.24,
      },
      {
        universe: 'sp_smallcap_600',
        name: 'S&P SmallCap 600',
        total: 149,
        eligible: 147,
        ineligible: 2,
        sectors_count: 11,
        top_sector_key: 'financial-services',
        top_sector_share: 0.19,
      },
    ];
    render(
      <MemoryRouter>
        <UniverseSection
          balances={balances}
          performers={overview.universe_performers}
          range="1M"
        />
      </MemoryRouter>,
    );

    const sp500 = within(screen.getByRole('region', { name: 'S&P 500 composition' }));
    expect(sp500.getByText('90')).toBeInTheDocument();
    const midcap = within(screen.getByRole('region', { name: 'S&P MidCap 400 composition' }));
    expect(midcap.getByText('72')).toBeInTheDocument();
    expect(midcap.getByText('industrials')).toBeInTheDocument();
    const smallcap = within(screen.getByRole('region', { name: 'S&P SmallCap 600 composition' }));
    expect(smallcap.getByText('147')).toBeInTheDocument();
    expect(screen.getAllByText('Market performers')).toHaveLength(1);
    expect(screen.queryByRole('region', { name: 'Crypto composition' })).not.toBeInTheDocument();
  });

  it('shows crypto with its eligibility and without sector figures', () => {
    const overview = makeOverview();
    const crypto: DashboardUniverseBalance = {
      universe: 'crypto',
      name: 'Crypto',
      total: 4,
      eligible: 3,
      ineligible: 1,
      sectors_count: null,
      top_sector_key: null,
      top_sector_share: null,
    };
    render(
      <MemoryRouter>
        <UniverseSection
          balances={[...overview.universe_balances, crypto]}
          performers={overview.universe_performers}
          range="1M"
        />
      </MemoryRouter>,
    );

    const summary = within(screen.getByRole('region', { name: 'Crypto composition' }));
    expect(summary.getByText('Eligible assets')).toBeInTheDocument();
    expect(summary.getByText('3')).toBeInTheDocument();
    expect(summary.queryByText(/sector/i)).not.toBeInTheDocument();
    expect(screen.queryByText('Top category')).not.toBeInTheDocument();
  });

  it('shows a per-list empty state when there are no performers', () => {
    const o = makeOverview({
      universe_performers: { best: [], worst: [] },
    });
    render(
      <MemoryRouter>
        <UniverseSection
          balances={o.universe_balances}
          performers={o.universe_performers}
          range="1M"
        />
      </MemoryRouter>,
    );
    expect(
      screen.getAllByText(/No price history in this range yet/),
    ).toHaveLength(2);
  });

  it('attaches a range chip to the performers that tracks the range', () => {
    const o = makeOverview();
    const { rerender } = render(
      <MemoryRouter>
        <UniverseSection
          balances={o.universe_balances}
          performers={o.universe_performers}
          range="1M"
        />
      </MemoryRouter>,
    );
    const chip = screen.getByTestId('performers-range-chip');
    expect(chip).toHaveTextContent('the past month');
    // The composition summary carries its own current-composition marker.
    expect(screen.getByText(/as it stands now/)).toBeInTheDocument();

    rerender(
      <MemoryRouter>
        <UniverseSection
          balances={o.universe_balances}
          performers={o.universe_performers}
          range="YTD"
        />
      </MemoryRouter>,
    );
    expect(screen.getByTestId('performers-range-chip')).toHaveTextContent(
      'year to date',
    );
  });
});
