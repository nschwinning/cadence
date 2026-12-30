import type { AssetList, UniverseKey } from '../types/api';

export const UNIVERSE_KEYS = ['sp500', 'sp_midcap_400'] as const satisfies readonly UniverseKey[];

export const UNIVERSE_NAMES: Readonly<Record<UniverseKey, string>> = {
  sp500: 'S&P 500',
  sp_midcap_400: 'S&P MidCap 400',
};

/** The index the one watchlist refers to, whatever universe a portfolio uses. */
export const WATCHLIST_INDEX_NAME = UNIVERSE_NAMES.sp500;

/** The universe a page address names; the S&P 500 without a valid one. */
export function parseUniverseKey(value: unknown): UniverseKey {
  return UNIVERSE_KEYS.find((key) => key === value) ?? 'sp500';
}

/** The address of the Assets page with `universe` chosen. */
export function assetsPath(universe: UniverseKey): string {
  return universe === 'sp500' ? '/assets' : `/assets?universe=${universe}`;
}

/** Name of a list within a sentence, e.g. "on the watchlist". */
export function inList(list: AssetList): string {
  return list === 'watchlist' ? 'on the watchlist' : `in the ${UNIVERSE_NAMES[list]} universe`;
}
