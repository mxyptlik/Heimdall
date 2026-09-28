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
