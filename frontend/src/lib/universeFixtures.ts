import type { AssetListEntry, CryptoUniverse, StockUniverse } from '../types/api';

export const SP500: StockUniverse = {
  kind: 'index',
  key: 'sp500',
  name: 'S&P 500',
  index: 'S&P 500',
  benchmark: 'SP500',
  min_target_stocks: 55,
  max_target_stocks: 400,
  target_stocks: null,
  current_stocks: 131,
  eligible_stocks: 129,
  last_update: null,
};

export const MIDCAP: StockUniverse = {
  ...SP500,
  key: 'sp_midcap_400',
  name: 'S&P MidCap 400',
  index: 'S&P MidCap 400',
  benchmark: 'SP_MIDCAP_400',
  max_target_stocks: 300,
  target_stocks: 55,
  current_stocks: 55,
  eligible_stocks: 55,
};

export const EMPTY_MIDCAP: StockUniverse = {
  ...MIDCAP,
  target_stocks: null,
  current_stocks: 0,
  eligible_stocks: 0,
};

export const SMALLCAP: StockUniverse = {
  ...MIDCAP,
  key: 'sp_smallcap_600',
  name: 'S&P SmallCap 600',
  index: 'S&P SmallCap 600',
  benchmark: 'SP_SMALLCAP_600',
  target_stocks: 150,
  current_stocks: 149,
  eligible_stocks: 147,
};

export const EMPTY_SMALLCAP: StockUniverse = {
  ...SMALLCAP,
  target_stocks: null,
  current_stocks: 0,
  eligible_stocks: 0,
};

export const CRYPTO: CryptoUniverse = {
  kind: 'crypto',
  key: 'crypto',
  name: 'Crypto',
  current_assets: 4,
  eligible_assets: 3,
};

export const EMPTY_CRYPTO: CryptoUniverse = { ...CRYPTO, current_assets: 0, eligible_assets: 0 };

export const UNIVERSES_URL = '/api/v1/universes';

export function listEntry(
  list: AssetListEntry['list'],
  marks: Partial<Omit<AssetListEntry, 'list'>> = {},
): AssetListEntry {
  return { list, is_pinned: false, removal_requested_at: null, ...marks };
}
