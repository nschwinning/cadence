import type {
  AssetList,
  AssetUniverse,
  PaperTradingSession,
  StockUniverse,
  Universe,
  UniverseKey,
} from '../types/api';
import { isRulesBased } from './portfolioManager';

export const UNIVERSE_KEYS = [
  'sp500',
  'sp_midcap_400',
  'sp_smallcap_600',
] as const satisfies readonly UniverseKey[];

const ASSET_UNIVERSE_KEYS = [
  ...UNIVERSE_KEYS,
  'crypto',
] as const satisfies readonly AssetUniverse[];

export const UNIVERSE_NAMES: Readonly<Record<AssetUniverse, string>> = {
  sp500: 'S&P 500',
  sp_midcap_400: 'S&P MidCap 400',
  sp_smallcap_600: 'S&P SmallCap 600',
  crypto: 'Crypto',
};

/** The index the one watchlist refers to, whatever universe a portfolio uses. */
export const WATCHLIST_INDEX_NAME = UNIVERSE_NAMES.sp500;

/** The stock universe `value` names; the S&P 500 without a valid one. */
export function parseUniverseKey(value: unknown): UniverseKey {
  return UNIVERSE_KEYS.find((key) => key === value) ?? 'sp500';
}

/** The universe a page address names, Crypto included; the S&P 500 without a valid one. */
export function parseAssetUniverse(value: unknown): AssetUniverse {
  return ASSET_UNIVERSE_KEYS.find((key) => key === value) ?? 'sp500';
}

export function findStockUniverse(
  universes: readonly Universe[] | undefined,
  key: UniverseKey | null,
): StockUniverse | undefined {
  return universes?.find(
    (universe): universe is StockUniverse => universe.kind === 'index' && universe.key === key,
  );
}

export function isEmptyUniverse(universe: Universe): boolean {
  return (universe.kind === 'index' ? universe.current_stocks : universe.current_assets) === 0;
}

/** The universes a portfolio trades, e.g. "S&P 500 + Crypto". Rules never trade crypto. */
export function portfolioUniverses(
  session: Pick<PaperTradingSession, 'strategy_key' | 'asset_types' | 'universe'>,
): string {
  const stocks = UNIVERSE_NAMES[session.universe];
  if (isRulesBased(session.strategy_key) || session.asset_types === 'stocks') return stocks;
  return session.asset_types === 'crypto'
    ? UNIVERSE_NAMES.crypto
    : `${stocks} + ${UNIVERSE_NAMES.crypto}`;
}

/** The address of the Assets page with `universe` chosen. */
export function assetsPath(universe: AssetUniverse): string {
  return universe === 'sp500' ? '/assets' : `/assets?universe=${universe}`;
}

/** Name of a list within a sentence, e.g. "on the watchlist". */
export function inList(list: AssetList): string {
  return list === 'watchlist' ? 'on the watchlist' : `in the ${UNIVERSE_NAMES[list]} universe`;
}
