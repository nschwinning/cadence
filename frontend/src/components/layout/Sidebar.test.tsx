import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { Sidebar } from './Sidebar';

function renderSidebar(initialEntry: string | { pathname: string; state: unknown } = '/') {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <Sidebar isOpen={false} onClose={() => {}} />
    </MemoryRouter>,
  );
}

/** Active nav links carry the emerald highlight class. */
function isHighlighted(link: HTMLElement): boolean {
  return link.className.includes('bg-emerald-500');
}

describe('Sidebar', () => {
  it('renders the Technical Indicators nav entry linking to its route', () => {
    renderSidebar();

    const link = screen.getByRole('link', { name: /technical indicators/i });
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute('href', '/technical-indicators');
  });

  it('renders the Watchlist nav entry linking to its route', () => {
    renderSidebar();

    const link = screen.getByRole('link', { name: /watchlist/i });
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute('href', '/watchlist');
  });

  it('renders the System nav entry linking to its route', () => {
    renderSidebar();

    const link = screen.getByRole('link', { name: /^system$/i });
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute('href', '/system');
  });

  it('renders the Account nav entry directly after System and Admin after Account', () => {
    renderSidebar();

    expect(screen.getByRole('link', { name: /^account$/i })).toHaveAttribute('href', '/account');
    expect(screen.getByRole('link', { name: /^admin$/i })).toHaveAttribute('href', '/admin');
    const labels = screen.getAllByRole('link').map((l) => l.textContent?.trim());
    expect(labels.indexOf('Account')).toBe(labels.indexOf('System') + 1);
    expect(labels.indexOf('Admin')).toBe(labels.indexOf('Account') + 1);
  });

  it('highlights Account on the account page', () => {
    renderSidebar('/account');

    expect(isHighlighted(screen.getByRole('link', { name: /^account$/i }))).toBe(true);
    expect(isHighlighted(screen.getByRole('link', { name: /^admin$/i }))).toBe(false);
  });

  it('highlights Admin on the admin page', () => {
    renderSidebar('/admin');

    expect(isHighlighted(screen.getByRole('link', { name: /^admin$/i }))).toBe(true);
  });

  it('renders a single Portfolios nav entry and no Paper Trading entry', () => {
    renderSidebar();

    const portfolios = screen.getAllByRole('link', { name: /portfolios/i });
    expect(portfolios).toHaveLength(1);
    expect(portfolios[0]).toHaveAttribute('href', '/portfolios');
    expect(
      screen.queryByRole('link', { name: /paper trading/i }),
    ).not.toBeInTheDocument();
  });

  it('highlights Watchlist (not Assets) on an asset detail page opened from the watchlist', () => {
    renderSidebar({ pathname: '/assets/AAPL', state: { from: 'watchlist' } });

    expect(isHighlighted(screen.getByRole('link', { name: /watchlist/i }))).toBe(true);
    expect(isHighlighted(screen.getByRole('link', { name: /^assets$/i }))).toBe(false);
  });

  it('highlights Assets (not Watchlist) on an asset detail page reached without watchlist state', () => {
    renderSidebar('/assets/AAPL');

    expect(isHighlighted(screen.getByRole('link', { name: /^assets$/i }))).toBe(true);
    expect(isHighlighted(screen.getByRole('link', { name: /watchlist/i }))).toBe(false);
  });

  it('renders the Orchestrators entry directly after Bots', () => {
    renderSidebar();

    const labels = screen.getAllByRole('link').map((link) => link.textContent?.trim());
    const bots = labels.indexOf('Bots');
    expect(bots).toBeGreaterThanOrEqual(0);
    expect(labels[bots + 1]).toBe('Orchestrators');
    expect(screen.getByRole('link', { name: /orchestrators/i })).toHaveAttribute(
      'href',
      '/orchestrators',
    );
  });

  it('highlights Orchestrators on an orchestrator detail route', () => {
    renderSidebar('/orchestrators/abc');

    expect(isHighlighted(screen.getByRole('link', { name: /orchestrators/i }))).toBe(true);
    expect(isHighlighted(screen.getByRole('link', { name: /^bots$/i }))).toBe(false);
  });
});
