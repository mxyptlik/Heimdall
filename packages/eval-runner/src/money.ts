// Exact spend math for the evaluation runner (T041). All arithmetic in
// integer nanos via the shared contracts decimal helpers; binary floats never
// touch money. Missing prices yield unknown spend, never zero.
import {
  nanosToDecimalString,
  parseDecimalToNanos,
  type Money,
  type PriceSchedule,
  type UsageRecord,
} from '@heimdall/contracts';

const UNITS_PER_MILLION = 1_000_000n;

export interface SpendResult {
  readonly spend?: Money;
  readonly unknownReason?: string;
}

function rateCost(units: number, perMillionUnits: string): bigint | undefined {
  const rate = parseDecimalToNanos(perMillionUnits);
  if (rate === undefined) return undefined;
  // tokens * (nanos per 1e6 units) / 1e6, half away from zero.
  const raw = BigInt(units) * rate;
  const rounded =
    raw >= 0n
      ? (raw + UNITS_PER_MILLION / 2n) / UNITS_PER_MILLION
      : -((-raw + UNITS_PER_MILLION / 2n) / UNITS_PER_MILLION);
  return rounded;
}

/**
 * Price one attempt's usage against a price schedule. Unknown when prices are
 * absent, currencies disagree, or any value is malformed. Never zero by
 * default: zero spend is only reported when every priced leg computes to zero.
 */
export function spendForUsage(usage: UsageRecord, prices: PriceSchedule | undefined): SpendResult {
  if (prices === undefined) return { unknownReason: 'no-price-schedule' };
  const present = [
    prices.input.currency,
    prices.output.currency,
    prices.reasoning?.currency,
    prices.request?.currency,
  ].filter((currency): currency is string => currency !== undefined);
  if (new Set(present).size > 1) return { unknownReason: 'mixed-currency-schedule' };
  const currency = prices.input.currency;
  let total = 0n;
  const input = rateCost(usage.inputTokens, prices.input.perMillionUnits);
  const output = rateCost(usage.outputTokens, prices.output.perMillionUnits);
  if (input === undefined || output === undefined) return { unknownReason: 'malformed-price-rate' };
  total += input + output;
  if (usage.reasoningTokens !== undefined) {
    if (prices.reasoning === undefined) return { unknownReason: 'reasoning-usage-unpriced' };
    const reasoning = rateCost(usage.reasoningTokens, prices.reasoning.perMillionUnits);
    if (reasoning === undefined) return { unknownReason: 'malformed-price-rate' };
    total += reasoning;
  }
  if (usage.requestCharges !== undefined) {
    if (usage.requestCharges.currency !== currency)
      return { unknownReason: 'request-charge-currency-mismatch' };
    const charge = parseDecimalToNanos(usage.requestCharges.amount);
    if (charge === undefined) return { unknownReason: 'malformed-request-charge' };
    total += charge;
  }
  return { spend: { currency, amount: nanosToDecimalString(total) } };
}

/** Add one spend to per-currency totals. Unknown spends only bump the counter. */
export function addSpend(
  totals: Record<string, bigint>,
  result: SpendResult,
): { unknown: boolean } {
  if (result.spend === undefined) return { unknown: true };
  const current = totals[result.spend.currency] ?? 0n;
  const delta = parseDecimalToNanos(result.spend.amount);
  if (delta === undefined) return { unknown: true };
  totals[result.spend.currency] = current + delta;
  return { unknown: false };
}

/** Render per-currency nanos totals as exact decimal strings. */
export function renderTotals(totals: Record<string, bigint>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [currency, nanos] of Object.entries(totals).sort(([a], [b]) => (a < b ? -1 : 1))) {
    out[currency] = nanosToDecimalString(nanos);
  }
  return out;
}

/**
 * Divide totals by a count for cost-per-successful-task. Empty when count is
 * zero (no division by zero, no invented baseline).
 */
export function divideTotals(
  totals: Record<string, bigint>,
  count: number,
): Record<string, string> {
  const out: Record<string, string> = {};
  if (count <= 0) return out;
  const divisor = BigInt(count);
  for (const [currency, nanos] of Object.entries(totals).sort(([a], [b]) => (a < b ? -1 : 1))) {
    const quotient = nanos / divisor;
    const remainder = nanos % divisor;
    const rounded = remainder * 2n >= divisor ? quotient + 1n : quotient;
    out[currency] = nanosToDecimalString(rounded);
  }
  return out;
}

/** Compare a nanos total against a decimal ceiling string. */
export function atOrAbove(total: bigint, ceiling: string): boolean | undefined {
  const limit = parseDecimalToNanos(ceiling);
  if (limit === undefined) return undefined;
  return total >= limit;
}
