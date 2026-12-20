// Admission cost bounds from real catalog prices (FE026).
//
// The coordinator refuses to dispatch an attempt whose worst-case cost cannot be
// bounded, so the composition root supplies a bound derived from the candidate's
// effective price schedule and the request's token needs. This delegates to the
// selection module's tested `upperBoundCallCost` rather than duplicating price
// arithmetic. A candidate with no usable price stays unbounded and is skipped,
// never guessed.
import type { CandidateProfile, Money } from '@heimdall/contracts';
import { upperBoundCallCost } from '../../selection/public.js';

export interface TokenNeeds {
  readonly inputTokens: number;
  readonly toolSchemaTokens: number;
  readonly outputReserveTokens: number;
}

/**
 * Worst-case admission bound: the full input (including tool schemas, priced
 * uncached) plus the reserved output. Undefined when a price is missing or the
 * schedule is internally inconsistent.
 */
export function attemptCostBound(record: CandidateProfile, needs: TokenNeeds): Money | undefined {
  return upperBoundCallCost(record.prices, {
    uncachedInputTokens: Math.max(0, needs.inputTokens + needs.toolSchemaTokens),
    cachedInputTokens: 0,
    outputTokens: Math.max(0, needs.outputReserveTokens),
    reasoningTokens: 0,
    reasoningBilledSeparately: false,
    requestCount: 0,
  });
}

export function boundFor(
  record: CandidateProfile | undefined,
  needs: TokenNeeds,
): Money | undefined {
  return record === undefined ? undefined : attemptCostBound(record, needs);
}

/** The overspend allowance applied to a policy cap, as a fraction. */
export const OVERSPEND_ALLOWANCE = { numerator: 12n, denominator: 10n } as const;

/**
 * A decimal amount scaled by the overspend allowance (1.2), exactly.
 *
 * A reservation is an upper bound on what an attempt may cost, and the settled cost is
 * usually lower, so enforcing exactly the policy cap would refuse a tenant who still has
 * real headroom. The allowance is what keeps the guard from being tighter than the policy
 * it enforces, and it is applied wherever the cap is compared so the in-memory ledger and
 * the durable reservation cannot disagree.
 *
 * Computed with integer arithmetic because the amounts are decimal *strings* compared with
 * Postgres `numeric` everywhere else: ×1.2 is ×12 at one extra decimal place, which is
 * exact for every decimal string. A float would silently round, and a rounded cap is a
 * different cap — the one thing a spend ceiling must not be.
 */
export function capWithOvershoot(amount: string): string {
  if (!/^\d+(\.\d+)?$/.test(amount)) throw new Error(`not a decimal amount: ${amount}`);
  const [whole = '0', frac = ''] = amount.split('.');
  const digits = BigInt(whole + frac) * OVERSPEND_ALLOWANCE.numerator;
  const scale = frac.length + 1;
  const text = digits.toString().padStart(scale + 1, '0');
  const cut = text.length - scale;
  return `${text.slice(0, cut)}.${text.slice(cut)}`;
}
