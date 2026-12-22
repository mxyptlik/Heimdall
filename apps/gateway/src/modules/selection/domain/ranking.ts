// Deterministic candidate ranking and reason trace (T015). Consumes hard
// eligibility verdicts (T010): ineligible candidates never rank, however
// cheap. Survivors need sufficient evidence or the configured eligible
// baseline; sparse evidence never masquerades as proven quality. Retention is
// sticky for continuing work: only an explicit pin, a compound request, or an
// authorized reselection with proven meaningful savings moves off the
// retained model. Baseline-relative quality floors apply when baseline
// evidence is supplied; cross-currency costs never compare numerically.
// Fixed inputs and snapshots yield identical rankings: the comparator is a
// total order ending in stable candidate ID.
import {
  makeError,
  parseDecimalToNanos,
  type CandidateId,
  type ErrorCode,
  type HeimdallError,
  type ModelPin,
  type Money,
} from '@heimdall/contracts';
import type { EligibilityVerdict, RejectionCode } from './eligibility.js';

export interface RankCosts {
  /** Expected total cost per candidate. Absent means unpriceable: never cheapest. */
  readonly expectedCost?: Money;
  /** Conservative quality evidence per candidate for compound choice. */
  readonly qualityLowerBound?: string;
  /** Reliability evidence for tie-breaks. */
  readonly successRate?: string;
}

export interface RankInputs {
  readonly verdicts: EligibilityVerdict[];
  readonly costs: Partial<Record<string, RankCosts>>;
  /** Retained candidate and whether continuity kept it. From the T013 decision. */
  readonly retainedCandidate?: CandidateId;
  readonly retentionHolds: boolean;
  readonly pin?: ModelPin;
  readonly compound: boolean;
  /** Configured eligible baseline for sparse evidence. Must itself be eligible. */
  readonly baseline?: CandidateId;
  /** Minimum savings that justify a switch on authorized reselection. */
  readonly minSavingsToSwitch: Money;
  /**
   * Measured quality of the profile baseline, when evaluation evidence
   * exists (T032+). Enables baseline-relative floors; absent means
   * presence-only certification.
   */
  readonly baselineQuality?: string;
  /** Maximum tolerated regression from baseline quality. From the effective policy. */
  readonly maxRegression?: string;
}

export interface RankedCandidate {
  readonly candidateId: CandidateId;
  readonly expectedCost?: Money;
}

export interface RankingTrace {
  readonly selected: CandidateId | null;
  readonly retained: boolean;
  readonly baselineUsed: boolean;
  readonly compared: { candidateId: CandidateId; expectedCost?: Money }[];
  readonly rejected: { candidateId: CandidateId; rejections: RejectionCode[] }[];
  readonly failure?: HeimdallError;
}

export type RankingResult =
  | {
      readonly ok: true;
      readonly primary: CandidateId;
      readonly fallbacks: CandidateId[];
      readonly trace: RankingTrace;
    }
  | { readonly ok: false; readonly error: HeimdallError; readonly trace: RankingTrace };

/**
 * Baseline-relative certification. A lower bound alone certifies only when
 * no baseline evidence exists yet; with a baseline, the bound must hold
 * after the tolerated regression. Malformed baselines fail closed.
 */
function certifiedQuality(inputs: RankInputs, candidateId: string): boolean {
  const lowerStr = inputs.costs[candidateId]?.qualityLowerBound;
  if (lowerStr === undefined) return false;
  if (inputs.baselineQuality === undefined) return true;
  const lower = parseDecimalToNanos(lowerStr);
  const baseline = parseDecimalToNanos(inputs.baselineQuality);
  const margin =
    inputs.maxRegression === undefined ? undefined : parseDecimalToNanos(inputs.maxRegression);
  if (lower === undefined || baseline === undefined || margin === undefined) return false;
  return lower + margin >= baseline;
}

function costEntry(
  candidateId: CandidateId,
  costs: Partial<Record<string, RankCosts>>,
): RankedCandidate {
  const expectedCost = costs[candidateId]?.expectedCost;
  return expectedCost === undefined ? { candidateId } : { candidateId, expectedCost };
}

function costNanos(cost: Money | undefined): bigint | undefined {
  if (!cost) return undefined;
  return parseDecimalToNanos(cost.amount);
}

function reliabilityNanos(rate: string | undefined): bigint | undefined {
  if (rate === undefined) return undefined;
  return parseDecimalToNanos(rate);
}

/** Total order: priced first, then same-currency cost, retained on ties, reliability, stable ID. */
function compareRanked(
  a: RankedCandidate,
  b: RankedCandidate,
  costs: Partial<Record<string, RankCosts>>,
  retained: CandidateId | undefined,
): number {
  const costA = costNanos(a.expectedCost);
  const costB = costNanos(b.expectedCost);
  if (costA !== undefined && costB === undefined) return -1;
  if (costA === undefined && costB !== undefined) return 1;
  if (costA !== undefined && costB !== undefined && costA !== costB) {
    // No exchange rates exist: cross-currency costs are incomparable and must
    // never decide cheapest. Reliability and stable ID decide instead.
    if (a.expectedCost?.currency === b.expectedCost?.currency) {
      return costA < costB ? -1 : 1;
    }
  }
  if (retained !== undefined) {
    if (a.candidateId === retained && b.candidateId !== retained) return -1;
    if (b.candidateId === retained && a.candidateId !== retained) return 1;
  }
  const relA = reliabilityNanos(costs[a.candidateId]?.successRate);
  const relB = reliabilityNanos(costs[b.candidateId]?.successRate);
  if (relA !== undefined && relB !== undefined && relA !== relB) {
    return relA > relB ? -1 : 1;
  }
  return a.candidateId < b.candidateId ? -1 : a.candidateId > b.candidateId ? 1 : 0;
}

function orderEligible(inputs: RankInputs, pool: EligibilityVerdict[]): RankedCandidate[] {
  const retained = inputs.retentionHolds ? inputs.retainedCandidate : undefined;
  return pool
    .map((v) => costEntry(v.candidateId as CandidateId, inputs.costs))
    .sort((a, b) => compareRanked(a, b, inputs.costs, retained));
}

function rejectedOf(
  inputs: RankInputs,
): { candidateId: CandidateId; rejections: RejectionCode[] }[] {
  return inputs.verdicts
    .filter((v) => !v.eligible)
    .map((v) => ({ candidateId: v.candidateId as CandidateId, rejections: v.rejections }));
}

function failureResult(
  inputs: RankInputs,
  code: ErrorCode,
  message: string,
  compared: RankedCandidate[],
): RankingResult {
  const error = makeError(code, message);
  return {
    ok: false,
    error,
    trace: {
      selected: null,
      retained: false,
      baselineUsed: false,
      compared: compared.map((c) => ({ ...c })),
      rejected: rejectedOf(inputs),
      failure: error,
    },
  };
}

/**
 * Rank eligible candidates deterministically. Ineligible verdicts feed the
 * trace only. Returns an explicit failure when nothing is certifiable.
 */
export function rankCandidates(inputs: RankInputs): RankingResult {
  const rejected = rejectedOf(inputs);
  const eligible = inputs.verdicts.filter((v) => v.eligible);
  if (eligible.length === 0) {
    return failureResult(
      inputs,
      'NO_ELIGIBLE_MODEL',
      'no candidate satisfies the hard requirements',
      [],
    );
  }

  if (inputs.pin !== undefined) {
    const pinned = eligible.find((v) => v.candidateId === inputs.pin?.candidate);
    if (pinned) {
      return successResult(
        inputs,
        pinned.candidateId as CandidateId,
        orderEligible(inputs, eligible),
        rejected,
        false,
      );
    }
    if (inputs.pin.allowFallback === false) {
      return failureResult(
        inputs,
        'POLICY_DENIED',
        'strict pin names a candidate outside the eligible set',
        [],
      );
    }
  }

  if (inputs.compound) {
    const best = bestConservativeEvidence(inputs, eligible);
    if (best) {
      return successResult(inputs, best, orderEligible(inputs, eligible), rejected, false);
    }
  }

  const certified = eligible.filter((v) => certifiedQuality(inputs, v.candidateId));
  if (certified.length === 0) {
    const baseline =
      inputs.baseline !== undefined
        ? eligible.find((v) => v.candidateId === inputs.baseline)
        : undefined;
    if (baseline) {
      return successResult(
        inputs,
        baseline.candidateId as CandidateId,
        orderEligible(inputs, eligible),
        rejected,
        true,
      );
    }
    return failureResult(
      inputs,
      'INSUFFICIENT_EVIDENCE',
      'no candidate has sufficient evidence and no eligible baseline is configured',
      eligible.map((v) => costEntry(v.candidateId as CandidateId, inputs.costs)),
    );
  }

  const ordered = orderEligible(inputs, certified);
  const cheapest = ordered[0];
  if (!cheapest) {
    return failureResult(inputs, 'NO_ELIGIBLE_MODEL', 'ranking produced no primary', []);
  }
  return successResult(inputs, cheapest.candidateId, ordered, rejected, false);
}

/** Best conservative quality evidence, then lowest same-currency cost. */
function bestConservativeEvidence(
  inputs: RankInputs,
  eligible: EligibilityVerdict[],
): CandidateId | undefined {
  let best: CandidateId | undefined;
  let bestQ: bigint | undefined;
  let bestCost: { nanos: bigint; currency: string } | undefined;
  for (const candidate of eligible) {
    const id = candidate.candidateId as CandidateId;
    const qStr = inputs.costs[id]?.qualityLowerBound;
    if (qStr === undefined) continue;
    const q = parseDecimalToNanos(qStr);
    if (q === undefined) continue;
    const cost = inputs.costs[id]?.expectedCost;
    const costNanosValue = cost ? parseDecimalToNanos(cost.amount) : undefined;
    if (best === undefined || bestQ === undefined || q > bestQ) {
      best = id;
      bestQ = q;
      bestCost =
        cost && costNanosValue !== undefined
          ? { nanos: costNanosValue, currency: cost.currency }
          : undefined;
    } else if (
      q === bestQ &&
      cost &&
      costNanosValue !== undefined &&
      bestCost &&
      cost.currency === bestCost.currency &&
      costNanosValue < bestCost.nanos
    ) {
      best = id;
      bestCost = { nanos: costNanosValue, currency: cost.currency };
    }
  }
  return best;
}

function successResult(
  inputs: RankInputs,
  primaryId: CandidateId,
  ordered: RankedCandidate[],
  rejected: { candidateId: CandidateId; rejections: RejectionCode[] }[],
  baselineUsed: boolean,
): RankingResult {
  let primary = primaryId;
  // Sticky retention: continuing work keeps its eligible model. No economics
  // apply here; explicit pins and compound requests already won above.
  if (
    inputs.retentionHolds &&
    inputs.retainedCandidate !== undefined &&
    inputs.pin === undefined &&
    !inputs.compound
  ) {
    const kept = ordered.find((c) => c.candidateId === inputs.retainedCandidate);
    if (kept) {
      primary = kept.candidateId;
    }
  } else if (!inputs.retentionHolds && inputs.retainedCandidate !== undefined) {
    // Authorized reselection with an eligible prior: a challenger needs
    // proven meaningful savings after switching costs to displace it.
    const kept = ordered.find((c) => c.candidateId === inputs.retainedCandidate);
    const challenger = ordered.find((c) => c.candidateId === primaryId);
    if (kept && challenger && challenger.candidateId !== kept.candidateId) {
      primary = applySavingsBar(inputs, kept, challenger);
    }
  }
  const retained = inputs.retainedCandidate !== undefined && primary === inputs.retainedCandidate;
  const fallbacks = ordered.map((c) => c.candidateId).filter((id) => id !== primary);
  return {
    ok: true,
    primary,
    fallbacks,
    trace: {
      selected: primary,
      retained,
      baselineUsed,
      compared: ordered.map((c) => ({ ...c })),
      rejected,
    },
  };
}

/** Keep the prior unless the challenger beats it by the savings threshold. */
function applySavingsBar(
  inputs: RankInputs,
  kept: RankedCandidate,
  challenger: RankedCandidate,
): CandidateId {
  if (
    kept.expectedCost &&
    challenger.expectedCost &&
    kept.expectedCost.currency === challenger.expectedCost.currency &&
    challenger.expectedCost.currency === inputs.minSavingsToSwitch.currency
  ) {
    const keptNanos = parseDecimalToNanos(kept.expectedCost.amount);
    const challengerNanos = parseDecimalToNanos(challenger.expectedCost.amount);
    const threshold = parseDecimalToNanos(inputs.minSavingsToSwitch.amount);
    if (
      keptNanos !== undefined &&
      challengerNanos !== undefined &&
      threshold !== undefined &&
      challengerNanos < keptNanos &&
      keptNanos - challengerNanos >= threshold
    ) {
      return challenger.candidateId;
    }
  }
  return kept.candidateId;
}
