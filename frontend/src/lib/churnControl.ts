import type { ChurnHoldRule, PaperTradingSession } from '../types/api';

export const MAX_CHURN_MIN_TRADE_USD = 1_000_000;
/** The drift band is entered in percentage points; 50 points = a 0.5 fraction. */
export const MAX_CHURN_DRIFT_BAND_POINTS = 50;
export const MAX_CHURN_MIN_HOLDING_DAYS = 365;

/** Form state for the three churn rules; numbers stay strings while the user types. */
export interface ChurnDraft {
  minTradeUsd: string;
  driftBandPoints: string;
  minHoldingDays: string;
}

export const DEFAULT_CHURN_DRAFT: ChurnDraft = {
  minTradeUsd: '100',
  driftBandPoints: '2',
  minHoldingDays: '5',
};

/** Per-field validity of a churn draft. */
export interface ChurnDraftErrors {
  minTradeUsd: boolean;
  driftBandPoints: boolean;
  minHoldingDays: boolean;
}

/** The rule values as sent to the API (drift band as a fraction). */
export interface ChurnValues {
  min_trade_usd: number;
  drift_band_pct: number;
  min_holding_days: number;
}

function inRange(raw: string, max: number): boolean {
  if (raw.trim() === '') return false;
  const value = Number(raw);
  return Number.isFinite(value) && value >= 0 && value <= max;
}

export function churnDraftErrors(draft: ChurnDraft): ChurnDraftErrors {
  return {
    minTradeUsd: !inRange(draft.minTradeUsd, MAX_CHURN_MIN_TRADE_USD),
    driftBandPoints: !inRange(draft.driftBandPoints, MAX_CHURN_DRIFT_BAND_POINTS),
    minHoldingDays:
      !inRange(draft.minHoldingDays, MAX_CHURN_MIN_HOLDING_DAYS) ||
      !Number.isInteger(Number(draft.minHoldingDays)),
  };
}

/** The API values for a valid draft, or `null` when any field is invalid. */
export function churnDraftToValues(draft: ChurnDraft): ChurnValues | null {
  const errors = churnDraftErrors(draft);
  if (errors.minTradeUsd || errors.driftBandPoints || errors.minHoldingDays) {
    return null;
  }
  return {
    min_trade_usd: Number(draft.minTradeUsd),
    // Round away float noise from the points → fraction conversion (2 → 0.02).
    drift_band_pct: Number((Number(draft.driftBandPoints) / 100).toFixed(6)),
    min_holding_days: Number(draft.minHoldingDays),
  };
}

/** A draft pre-filled with a session's stored rule values. */
export function churnDraftFromSession(session: PaperTradingSession): ChurnDraft {
  return {
    minTradeUsd: String(session.churn_min_trade_usd),
    driftBandPoints: String(Number((session.churn_drift_band_pct * 100).toFixed(4))),
    minHoldingDays: String(session.churn_min_holding_days),
  };
}

/** One display line per rule, with a rule set to 0 shown as off. */
export function churnRuleLines(session: PaperTradingSession): string[] {
  const minTrade = session.churn_min_trade_usd;
  const band = Number((session.churn_drift_band_pct * 100).toFixed(4));
  const days = session.churn_min_holding_days;
  return [
    `Min trade: ${minTrade === 0 ? 'off' : `$${minTrade.toLocaleString('en-US')}`}`,
    `Drift band: ${band === 0 ? 'off' : `${band} pts`}`,
    `Min holding: ${days === 0 ? 'off' : `${days} ${days === 1 ? 'day' : 'days'}`}`,
  ];
}

export const CHURN_RULE_LABELS: Record<ChurnHoldRule, string> = {
  min_holding_period: 'Minimum holding period',
  drift_band: 'Drift band',
  min_trade_size: 'Minimum trade size',
  cash_cap: 'Cash cap',
};
