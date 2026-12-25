import type { AIPortfolioEvent, RuleVersion } from '../types/api';

const RULE_VERSIONS: readonly RuleVersion[] = ['with_indicators', 'without_indicators'];
const ACTIONS = ['bought', 'kept', 'sold'] as const;
const CONDITION_KEYS = [
  'close_above_sma200',
  'sma50_above_sma200',
  'sma200_not_falling',
  'macd_histogram_positive',
  'rsi_above_50',
  'above_close_120_days_ago',
] as const;

export type RulesAction = (typeof ACTIONS)[number];
export type RulesConditionKey = (typeof CONDITION_KEYS)[number];

export type RulesCondition = {
  readonly key: RulesConditionKey;
  readonly passed: boolean;
  readonly value: number | null;
  /** What the value is compared with. */
  readonly reference: number | null;
};

/** One stock on the decision day; without a rank its prices were not enough. */
export type RulesStock = {
  readonly ticker: string;
  readonly rank: number | null;
  readonly score: number | null;
  readonly weight: number;
  readonly trendPassed: boolean | null;
  readonly confirmationPassed: boolean | null;
  readonly conditions: readonly RulesCondition[];
  /** Null for a stock that was neither held nor bought. */
  readonly action: RulesAction | null;
  readonly reason: string | null;
};

/** What the rules decided in one rebalance. Mirrors the backend `RulesRecord`. */
export type RulesRun = {
  readonly ruleVersion: RuleVersion;
  /** The day of the last closes used. */
  readonly decisionDay: string;
  readonly positions: number;
  readonly rankLimit: number;
  readonly eligibleStocks: number;
  readonly rankedStocks: number;
  readonly stocks: readonly RulesStock[];
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function isNullableNumber(value: unknown): value is number | null {
  return value === null || typeof value === 'number';
}

function isNullableBoolean(value: unknown): value is boolean | null {
  return value === null || typeof value === 'boolean';
}

/** The parsed items, or null when one of them cannot be read. */
function parseAll<Item>(value: unknown, parse: (item: unknown) => Item | null): Item[] | null {
  if (!Array.isArray(value)) return null;
  const items: Item[] = [];
  for (const raw of value) {
    const item = parse(raw);
    if (item === null) return null;
    items.push(item);
  }
  return items;
}

function parseCondition(raw: unknown): RulesCondition | null {
  if (!isRecord(raw)) return null;
  const { passed, value, reference } = raw;
  const key = CONDITION_KEYS.find((known) => known === raw.key);
  if (key === undefined || typeof passed !== 'boolean') return null;
  if (!isNullableNumber(value) || !isNullableNumber(reference)) return null;
  return { key, passed, value, reference };
}

function parseStock(raw: unknown): RulesStock | null {
  if (!isRecord(raw)) return null;
  const { ticker, rank, score, weight, reason } = raw;
  const trendPassed = raw.trend_passed;
  const confirmationPassed = raw.confirmation_passed;
  const action = raw.action === null ? null : ACTIONS.find((known) => known === raw.action);
  const conditions = parseAll(raw.conditions, parseCondition);
  if (typeof ticker !== 'string' || typeof weight !== 'number') return null;
  if (!isNullableNumber(rank) || !isNullableNumber(score)) return null;
  if (!isNullableBoolean(trendPassed) || !isNullableBoolean(confirmationPassed)) return null;
  if (action === undefined || conditions === null) return null;
  if (reason !== null && typeof reason !== 'string') return null;
  return {
    ticker,
    rank,
    score,
    weight,
    trendPassed,
    confirmationPassed,
    conditions,
    action,
    reason,
  };
}

/** The decision stored with a rules-based rebalance, or null when it is not a readable one. */
export function parseRulesRun(payload: unknown): RulesRun | null {
  if (!isRecord(payload)) return null;
  const ruleVersion = RULE_VERSIONS.find((known) => known === payload.rule_version);
  const stocks = parseAll(payload.stocks, parseStock);
  const decisionDay = payload.decision_day;
  const { positions } = payload;
  const rankLimit = payload.rank_limit;
  const eligibleStocks = payload.eligible_stocks;
  const rankedStocks = payload.ranked_stocks;
  if (ruleVersion === undefined || stocks === null) return null;
  if (typeof decisionDay !== 'string' || typeof positions !== 'number') return null;
  if (typeof rankLimit !== 'number') return null;
  if (typeof eligibleStocks !== 'number' || typeof rankedStocks !== 'number') return null;
  return { ruleVersion, decisionDay, positions, rankLimit, eligibleStocks, rankedStocks, stocks };
}

/** Whether the order that a decision called for went out. */
export type OrderOutcome = 'placed' | 'held_back' | 'failed';

/** What became of the order for a decision, from the run's churn holds and order results. */
export function orderOutcome(
  event: AIPortfolioEvent,
  ticker: string,
  action: RulesAction,
): OrderOutcome {
  if (action === 'kept') return 'placed';
  const isSide = (side: unknown) => (side === 'sell') === (action === 'sold');
  const isHeldBack = event.churn_holds?.some((hold) => hold.ticker === ticker && isSide(hold.side));
  if (isHeldBack) return 'held_back';
  const hasFailed = event.actions_taken?.some(
    (order) => order.ticker === ticker && isSide(order.side) && order.executed === false,
  );
  return hasFailed ? 'failed' : 'placed';
}
