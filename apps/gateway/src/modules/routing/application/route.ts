// Route preparation use case (T027). Authenticates the caller, captures one
// immutable policy snapshot and catalog snapshot, assembles features and
// tools, applies retention and ranking, and returns full route metadata with
// compact caller state. Snapshots are read once up front and threaded
// through: nothing re-reads mid-decision, so concurrent refreshes cannot
// change a decision under evaluation. Pure ranking code takes no stores.
// Cost and measurement inputs arrive per candidate from the composition
// root; real profile wiring lands with evaluation-backed ingestion.
import { randomBytes } from 'node:crypto';
import {
  makeError,
  validatorFor,
  type CandidateId,
  type CandidateProfile,
  type HeimdallError,
  type Money,
  type PolicyRule,
  type PolicyVersion,
  type RouteRequest,
  type RouteResult,
  type TenantId,
  type ToolDefinition,
} from '@heimdall/contracts';
import { resolvePolicy } from '../../access/public.js';
import {
  composeRoute,
  filterEligible,
  type CandidateMeasurements,
  type RankCosts,
} from '../../selection/public.js';
import { reduceContinuity } from '../../understanding/public.js';
import { understand, type FeatureBundle } from '../../understanding/public.js';
import type { ClassifierThresholds } from '../../understanding/public.js';
import type { FeatureCache } from '../../understanding/public.js';
import type { JudgeFn } from '../../understanding/public.js';
import type { SnapshotPayload } from '../../catalog/public.js';
import type { CandidateContext, EvidenceProvenance } from './evidence.js';

/** Reserved tenant holding the operator-published platform baseline. Pattern-valid by convention so it can cross validation boundaries. */
export const PLATFORM_TENANT = 'ten_platform0000';

export interface RouteStores {
  verifyApiKey(
    key: string,
  ): Promise<{ ok: true; value: { tenantId: TenantId } } | { ok: false; error: HeimdallError }>;
  getPolicy(tenant: TenantId, version: PolicyVersion): Promise<PolicyRule | null>;
  latestPolicyVersion(tenant: TenantId): Promise<PolicyVersion | null>;
  getActiveSnapshot(): Promise<SnapshotPayload | null>;
}

export interface CandidateInputs {
  readonly costs: RankCosts;
  readonly measurements: CandidateMeasurements;
  /** Where the numbers came from; reported on the route so priors are never mistaken for measurements. */
  readonly provenance?: EvidenceProvenance;
}

/** Risk tiers whose work must match the baseline model's quality exactly (no regression). */
const NO_REGRESSION_RISKS = new Set(['high', 'critical']);

export interface RouteServiceDeps {
  readonly stores: RouteStores;
  readonly cache: FeatureCache<FeatureBundle>;
  readonly judge: JudgeFn;
  /** Judge identity for feature-cache keys. The composition root takes it from the wired judge. */
  readonly judgeVersion: string;
  /**
   * Calibrated decision thresholds (T042 artifact), validated against the
   * wired judge's model/projector/rubric binding by the composition root.
   * Absent means the provisional thresholds stay in force.
   */
  readonly classifierThresholds?: ClassifierThresholds;
  readonly classifierEndpoints: { regions: string[]; providers: string[] };
  readonly estimateTokens: (text: string) => number;
  readonly estimateToolTokens: (definition: ToolDefinition) => number;
  /**
   * Ranking inputs for one candidate on this request. The context carries Jev's
   * intent and the token needs so quality can be intent-specific and cost real.
   */
  readonly resolveCandidateInputs: (
    record: CandidateProfile,
    context: CandidateContext,
  ) => CandidateInputs | undefined;
  readonly newId?: () => string;
  readonly now?: () => number;
  /** Classifier time slice in ms. Calibrated in load benchmarks (T046). */
  readonly classifierBudgetMs?: number;
  /** Development opt-in for fixture catalog records. Production always false. */
  readonly allowFixture: boolean;
}

export interface PrepareInputs {
  readonly request: RouteRequest;
  readonly apiKey: string;
}

export type PrepareResult =
  | { readonly ok: true; readonly route: RouteResult }
  | { readonly ok: false; readonly error: HeimdallError };

function fail(
  code:
    | 'INVALID_REQUEST'
    | 'POLICY_DENIED'
    | 'NO_ELIGIBLE_MODEL'
    | 'INSUFFICIENT_EVIDENCE'
    | 'ESSENTIAL_TOOLS_DO_NOT_FIT'
    | 'CATALOG_STALE',
  message: string,
): PrepareResult {
  return { ok: false, error: makeError(code, message) };
}

function freshId(): string {
  return randomBytes(8).toString('hex');
}

/**
 * Prepare one route: authenticate, snapshot, understand, retain, rank, and
 * describe. Deterministic modulo decision/state identifiers.
 */
export async function prepareRoute(
  inputs: PrepareInputs,
  deps: RouteServiceDeps,
): Promise<PrepareResult> {
  if (!validatorFor('routeRequest')(inputs.request)) {
    return fail('INVALID_REQUEST', 'request fails routeRequest validation');
  }
  const auth = await deps.stores.verifyApiKey(inputs.apiKey);
  if (!auth.ok) return { ok: false, error: auth.error };
  const tenantId = auth.value.tenantId;

  const platformVersion = await deps.stores.latestPolicyVersion(PLATFORM_TENANT as TenantId);
  if (!platformVersion) {
    return fail('INVALID_REQUEST', 'platform policy is not published');
  }
  const [platformRule, tenantRule] = await Promise.all([
    deps.stores.getPolicy(PLATFORM_TENANT as TenantId, platformVersion),
    deps.stores.getPolicy(tenantId, inputs.request.policyRef),
  ]);
  if (!platformRule) return fail('INVALID_REQUEST', 'platform policy is not published');
  if (!tenantRule) {
    return fail('POLICY_DENIED', `unknown policy version ${inputs.request.policyRef}`);
  }
  const resolved = resolvePolicy({
    platform: platformRule,
    platformVersion,
    tenant: { version: inputs.request.policyRef, override: tenantRule },
    authenticatedTenant: tenantId,
  });
  if (!resolved.ok) return { ok: false, error: resolved.error };
  const policy = resolved.effective.rule;

  const snapshot = await deps.stores.getActiveSnapshot();
  if (!snapshot) return fail('CATALOG_STALE', 'no active catalog snapshot');
  const candidates = deps.allowFixture
    ? snapshot.records
    : snapshot.records.filter((record) => !record.fixture);
  if (candidates.length === 0) {
    return fail('NO_ELIGIBLE_MODEL', 'catalog snapshot holds no servable candidates');
  }

  const now = deps.now ?? Date.now;
  const classifierBudgetMs = deps.classifierBudgetMs ?? 5000;
  const features = await understand({
    request: inputs.request,
    ...(inputs.request.routingState === undefined
      ? {}
      : { priorState: inputs.request.routingState }),
    tenantId,
    policy,
    classifierEndpoints: deps.classifierEndpoints,
    judgeVersion: deps.judgeVersion,
    ...(deps.classifierThresholds === undefined ? {} : { thresholds: deps.classifierThresholds }),
    estimateTokens: deps.estimateTokens,
    cache: deps.cache,
    judge: deps.judge,
    signal: new AbortController().signal,
    deadlineAtMs: now() + classifierBudgetMs,
    now,
  });

  const catalogDefs = inputs.request.toolSelection?.catalog ?? [];
  const tokenNeeds = {
    inputTokens: deps.estimateTokens(JSON.stringify(inputs.request.messages)),
    toolSchemaTokens: catalogDefs.reduce((sum, def) => sum + deps.estimateToolTokens(def), 0),
    requiredOutputTokens: inputs.request.contextRequirements?.requiredOutputTokens ?? 2000,
  };
  const measurements: Partial<Record<string, CandidateMeasurements>> = {};
  const costs: Partial<Record<string, RankCosts>> = {};
  const provenance: Partial<Record<string, EvidenceProvenance>> = {};
  const candidateContext: CandidateContext = { intent: features.intent, tokenNeeds };
  for (const record of candidates) {
    const resolvedInputs = deps.resolveCandidateInputs(record, candidateContext);
    if (!resolvedInputs) continue;
    measurements[record.candidateId] = resolvedInputs.measurements;
    costs[record.candidateId] = resolvedInputs.costs;
    if (resolvedInputs.provenance !== undefined) {
      provenance[record.candidateId] = resolvedInputs.provenance;
    }
  }
  // Quality floor for THIS request: the policy names a reference candidate, its
  // quality for this intent is the baseline, and the tolerated regression shrinks
  // to zero when the work is high-risk (declared or escalated by the classifier).
  // So easy work may go to a cheaper model while risky work stays at baseline quality.
  const baselineQuality = measurements[policy.quality.reference]?.qualityLowerBound;
  const riskFloor = features.riskEscalated || NO_REGRESSION_RISKS.has(features.declaredRisk);
  const maxRegression = riskFloor ? '0' : policy.quality.maxRegression;
  const priorVerdicts = filterEligible({
    request: inputs.request,
    candidates,
    policy,
    tokenNeeds,
    measurements,
    nowMs: now(),
  });
  const priorCandidate = inputs.request.routingState?.priorCandidate;
  const priorVerdict = priorVerdicts.find((v) => v.candidateId === priorCandidate);
  const continuity = reduceContinuity({
    profile: inputs.request.applicationProfile,
    ...(priorCandidate === undefined ? {} : { priorCandidate }),
    ...(inputs.request.routingState === undefined
      ? {}
      : { priorState: inputs.request.routingState }),
    continues: features.continues,
    uncertain: features.uncertain,
    ...(inputs.request.reevaluation === undefined
      ? {}
      : { reevaluation: inputs.request.reevaluation.reason }),
    ...(inputs.request.modelPin === undefined ? {} : { pin: inputs.request.modelPin }),
    retainedEligible: priorVerdict?.eligible ?? false,
    stateRevisionStale: false,
    // V1 requests carry no compound marker; compound routing applies when
    // flagged upstream (T015 covers flagged use). Never inferred here.
    compound: false,
  });

  const composed = composeRoute({
    request: inputs.request,
    candidates,
    policy,
    costs,
    measurements,
    // Relevance judgments arrive without a batch-B runner in V1, so only
    // essential tools can be selected here; semantic relevance wiring is
    // pending for tool-assembly integrations (see T038). Conservative default.
    relevance: {},
    relevanceThreshold: 1,
    tokenBudget: 100000,
    estimateToolTokens: deps.estimateToolTokens,
    estimatedToolSchemaTokens: tokenNeeds.toolSchemaTokens,
    inputTokens: tokenNeeds.inputTokens,
    requiredOutputTokens: tokenNeeds.requiredOutputTokens,
    nowMs: now(),
    // The eligible prior rides along in both branches: sticky retention when
    // continuity holds, savings-barred reselection otherwise.
    ...(priorVerdict?.eligible === true && priorCandidate !== undefined
      ? { retainedCandidate: priorCandidate }
      : {}),
    retentionHolds: continuity.action === 'retain',
    ...(inputs.request.modelPin === undefined ? {} : { pin: inputs.request.modelPin }),
    compound: false,
    minSavingsToSwitch: { currency: 'USD', amount: '0.05' },
    maxRegression,
    ...(baselineQuality === undefined ? {} : { baselineQuality }),
  });
  if (!composed.ok) return { ok: false, error: composed.error };

  const newId = deps.newId ?? freshId;
  const core = newId();
  const state = newId();
  const winner = candidates.find((c) => c.candidateId === composed.decision.candidate);
  const firstText = inputs.request.messages
    .flatMap((message) => message.content)
    .find((block) => block.type === 'text');
  const estimatedCost = costs[composed.decision.candidate]?.expectedCost;
  const route: RouteResult = {
    decisionId: `dec_${core}`,
    candidateId: composed.decision.candidate,
    ...(winner === undefined ? {} : { candidateRevision: winner.revision }),
    selectedToolIds: composed.decision.selectedToolIds,
    rankedFallbacks: composed.decision.fallbacks,
    reasonCodes: [
      continuity.action === 'retain' ? 'model_retained' : 'model_selected',
      ...(inputs.request.modelPin === undefined ? [] : (['model_pinned'] as const)),
      ...(composed.decision.trace.ranking.baselineUsed ? (['baseline_used'] as const) : []),
      ...(features.degraded ? (['classifier_degraded'] as const) : []),
      ...(features.uncertain ? (['continuity_uncertain'] as const) : []),
      ...(composed.decision.trace.repaired ? (['tools_repaired'] as const) : []),
      ...(baselineQuality === undefined ? [] : (['quality_floor_applied'] as const)),
      ...(riskFloor ? (['risk_floor'] as const) : []),
      // Which kind of evidence chose this model: a starting estimate or a measurement.
      ...(provenance[composed.decision.candidate] === undefined
        ? []
        : [`evidence_${provenance[composed.decision.candidate]}` as const]),
      `fallbacks_${composed.decision.fallbacks.length}`,
    ],
    dependencyVersions: {
      policy: inputs.request.policyRef,
      catalog: snapshot.revision,
      classifier: deps.judgeVersion,
    },
    ...(estimatedCost === undefined ? {} : { estimatedCost }),
    routingState: {
      stateVersion: 'v1',
      priorCandidate: composed.decision.candidate,
      objective:
        inputs.request.routingState?.objective ??
        (firstText && firstText.type === 'text' ? firstText.text.slice(0, 200) : 'untitled'),
      parentRevision: `pr_${state}`,
    },
    retention: {
      retained: continuity.action === 'retain',
      ...(continuity.action === 'retain'
        ? { reason: 'continuing_task' }
        : { reason: 'fresh_selection' }),
    },
  };
  if (!validatorFor('routeResult')(route)) {
    return fail('INVALID_REQUEST', 'assembled route fails routeResult validation');
  }
  return { ok: true, route };
}
