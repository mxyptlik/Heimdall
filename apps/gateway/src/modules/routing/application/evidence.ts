// Real-candidate evidence resolver (CAT-06, hybrid evidence decision 2026-12-20).
//
// Turns a catalog record plus what we know about THIS request (Jev's intent, the
// token needs) into the ranking inputs the selection engine requires: a quality
// lower bound, a success rate, a p99 latency and an expected cost.
//
// Evidence comes from two places, in this order of authority:
//   1. measured — evaluation results for this model and intent (sampleCount > 0);
//   2. prior    — the founder-approved shortlist's tier estimates (shortlist.v1.json).
// Measured values replace priors field by field. A record with neither is left
// unresolved (and therefore ineligible); nothing is guessed beyond the manifest.
// Expected cost is computed from the record's own price schedule and the request's
// token needs, so cheaper models genuinely rank cheaper.
import type { CandidateProfile, Money } from '@heimdall/contracts';
import { expectedCallCost } from '../../selection/public.js';
import type { CandidateInputs } from './route.js';

export type EvidenceProvenance = 'measured' | 'prior' | 'mixed' | 'fixture';

export interface ShortlistTierPrior {
  /** Quality lower bound by intent; `default` covers intents not listed. Exact decimal strings. */
  readonly quality: Readonly<Record<string, string>> & { readonly default: string };
  readonly successRate: string;
  readonly p99Ms: number;
}

export interface ShortlistManifest {
  readonly version: string;
  readonly priorSource: string;
  /** OpenRouter ID of the model whose quality sets the baseline for regression floors. */
  readonly baselineModel?: string;
  readonly tierPriors: Readonly<Record<string, ShortlistTierPrior>>;
  readonly models: readonly { readonly openRouterId: string; readonly tier: string }[];
}

/** One evaluation result for a model and intent. Only present when actually measured. */
export interface MeasuredEvidence {
  readonly qualityLowerBound?: string;
  readonly successRate?: string;
  readonly p99Ms?: number;
  /** Number of evaluated tasks behind the values. Zero or absent means not measured. */
  readonly sampleCount: number;
}

/** Looks up measured evidence by exact model ID and intent. */
export type MeasuredEvidenceLookup = (
  modelId: string,
  intent: string,
) => MeasuredEvidence | undefined;

export interface CandidateContext {
  /** Jev's dominant intent label for the request (`other` when unknown or degraded). */
  readonly intent: string;
  readonly tokenNeeds: {
    readonly inputTokens: number;
    readonly toolSchemaTokens: number;
    readonly requiredOutputTokens: number;
  };
}

export interface EvidenceResolverOptions {
  readonly manifest: ShortlistManifest;
  readonly measured?: MeasuredEvidenceLookup;
  /** Development-only fixed inputs for synthetic fixture records; omit in production. */
  readonly fixtureInputs?: CandidateInputs;
}

const DECIMAL = /^\d+(\.\d{1,9})?$/;

/** Validate a manifest so a malformed prior fails at startup, not at request time. */
export function validateShortlistManifest(value: unknown): string[] {
  const errors: string[] = [];
  const m = value as Partial<ShortlistManifest> | null;
  if (!m || typeof m !== 'object') return ['manifest is not an object'];
  if (typeof m.version !== 'string') errors.push('version missing');
  if (typeof m.priorSource !== 'string') errors.push('priorSource missing');
  if (!m.tierPriors || typeof m.tierPriors !== 'object') errors.push('tierPriors missing');
  if (!Array.isArray(m.models) || m.models.length === 0) errors.push('models missing');
  for (const [tier, prior] of Object.entries(m.tierPriors ?? {})) {
    if (!prior?.quality || typeof prior.quality.default !== 'string') {
      errors.push(`tier ${tier}: quality.default missing`);
    }
    for (const [intent, q] of Object.entries(prior?.quality ?? {})) {
      if (typeof q !== 'string' || !DECIMAL.test(q) || Number(q) > 1) {
        errors.push(`tier ${tier}: quality.${intent} is not a fraction`);
      }
    }
    if (typeof prior?.successRate !== 'string' || !DECIMAL.test(prior.successRate)) {
      errors.push(`tier ${tier}: successRate is not a fraction`);
    }
    if (!Number.isInteger(prior?.p99Ms) || (prior?.p99Ms ?? 0) <= 0) {
      errors.push(`tier ${tier}: p99Ms must be a positive integer`);
    }
  }
  const seen = new Set<string>();
  for (const model of m.models ?? []) {
    if (typeof model?.openRouterId !== 'string') errors.push('model without openRouterId');
    else if (seen.has(model.openRouterId)) errors.push(`duplicate model ${model.openRouterId}`);
    else seen.add(model.openRouterId);
    if (!m.tierPriors?.[model?.tier]) errors.push(`model ${model?.openRouterId}: unknown tier`);
  }
  if (m.baselineModel !== undefined && !seen.has(m.baselineModel)) {
    errors.push('baselineModel is not in models');
  }
  return errors;
}

/** Expected cost of one call for this request, from the record's own prices. */
export function expectedCostFor(
  record: CandidateProfile,
  tokenNeeds: CandidateContext['tokenNeeds'],
): Money | undefined {
  return expectedCallCost(record.prices, {
    expectedUncachedInputTokens: tokenNeeds.inputTokens + tokenNeeds.toolSchemaTokens,
    expectedCachedInputTokens: 0,
    cacheHitProbability: '0',
    // The caller's required output is the expected output until usage evidence exists.
    expectedOutputTokens: tokenNeeds.requiredOutputTokens,
    expectedReasoningTokens: 0,
    reasoningBilledSeparately: false,
    expectedRequests: 0,
  });
}

export interface ResolvedCandidateInputs extends CandidateInputs {
  readonly provenance: EvidenceProvenance;
}

/**
 * Build the resolver the route service calls once per candidate per request.
 * Returns undefined when a record has no usable evidence, which keeps it ineligible.
 */
export function createEvidenceResolver(
  options: EvidenceResolverOptions,
): (record: CandidateProfile, context?: CandidateContext) => ResolvedCandidateInputs | undefined {
  const tierByModel = new Map(options.manifest.models.map((m) => [m.openRouterId, m.tier]));
  return (record, context) => {
    if (record.fixture) {
      return options.fixtureInputs === undefined
        ? undefined
        : { ...options.fixtureInputs, provenance: 'fixture' };
    }
    if (context === undefined) return undefined;
    const modelId = record.model.model;
    const tier = tierByModel.get(modelId);
    const prior = tier === undefined ? undefined : options.manifest.tierPriors[tier];
    const measured = options.measured?.(modelId, context.intent);
    const hasMeasured = measured !== undefined && measured.sampleCount > 0;

    const priorQuality = prior?.quality[context.intent] ?? prior?.quality.default;
    const pick = <T>(measuredValue: T | undefined, priorValue: T | undefined) =>
      hasMeasured && measuredValue !== undefined
        ? { value: measuredValue, from: 'measured' as const }
        : priorValue !== undefined
          ? { value: priorValue, from: 'prior' as const }
          : undefined;
    const quality = pick(measured?.qualityLowerBound, priorQuality);
    const success = pick(measured?.successRate, prior?.successRate);
    const p99 = pick(measured?.p99Ms, prior?.p99Ms);
    if (quality === undefined || success === undefined || p99 === undefined) return undefined;

    const sources = new Set([quality.from, success.from, p99.from]);
    const provenance: EvidenceProvenance =
      sources.size > 1 ? 'mixed' : sources.has('measured') ? 'measured' : 'prior';
    const expectedCost = expectedCostFor(record, context.tokenNeeds);
    return {
      provenance,
      costs: {
        ...(expectedCost === undefined ? {} : { expectedCost }),
        qualityLowerBound: quality.value,
        successRate: success.value,
      },
      measurements: {
        qualityLowerBound: quality.value,
        successRate: success.value,
        p99Ms: p99.value,
      },
    };
  };
}
