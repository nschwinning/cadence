import { describe, expect, it } from 'vitest';
import { isManaged, isRulesBased, managerLabel } from './portfolioManager';

describe('managerLabel', () => {
  it.each([
    ['ai_buy_hold', 'AI-managed'],
    ['technical_rules', 'Rules with indicators'],
    ['ranking_rules', 'Rules without indicators'],
    ['equal_weight', 'equal_weight'],
  ])('names what manages %s', (strategyKey, label) => {
    expect(managerLabel(strategyKey)).toBe(label);
  });
});

describe('isRulesBased', () => {
  it('is true for both rule versions only', () => {
    expect(
      ['ai_buy_hold', 'technical_rules', 'ranking_rules', 'equal_weight'].filter(isRulesBased),
    ).toEqual(['technical_rules', 'ranking_rules']);
  });
});

describe('isManaged', () => {
  it('covers AI and rules but no other strategy', () => {
    expect(
      ['ai_buy_hold', 'technical_rules', 'ranking_rules', 'equal_weight'].filter(isManaged),
    ).toEqual(['ai_buy_hold', 'technical_rules', 'ranking_rules']);
  });
});
