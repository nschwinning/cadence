const AI_STRATEGY_KEY = 'ai_buy_hold';

const RULES_LABELS: ReadonlyMap<string, string> = new Map([
  ['technical_rules', 'Rules with indicators'],
  ['ranking_rules', 'Rules without indicators'],
]);

/** Whether technical rules instead of AI manage a session with this strategy key. */
export function isRulesBased(strategyKey: string): boolean {
  return RULES_LABELS.has(strategyKey);
}

/** Whether Cadence rebalances the session, so that it can have a savings plan. */
export function isManaged(strategyKey: string): boolean {
  return strategyKey === AI_STRATEGY_KEY || isRulesBased(strategyKey);
}

/** What manages a session, for lists and headers; other strategies keep their raw key. */
export function managerLabel(strategyKey: string): string {
  if (strategyKey === AI_STRATEGY_KEY) return 'AI-managed';
  return RULES_LABELS.get(strategyKey) ?? strategyKey;
}
