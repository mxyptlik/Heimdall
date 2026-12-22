// Request-understanding service (T026). Combines deterministic facts
// (modalities, context needs, caller declarations) with bounded semantic
// features, then hands a typed bundle downstream. Exactly one semantic stage
// runs per call: independent batch-A questions over shared state. The
// tool-dependent batch stays deferred to tool selection, which shortlists in
// code first. Classifier egress is enforced before any semantic call: denied
// egress takes the deterministic safe-default path, never a silent bypass.
// Classifier failure degrades to the same safe path without relaxing policy.
// Score thresholds below are provisional (0.5); calibration owns the real
// values in T042. The semantic-to-boolean mapping here is the documented
// glue its production evolution keeps; cross-cut outcome: hard policy is
// data the service never writes.
import {
  digestCanonical,
  type HeimdallError,
  type PolicyRule,
  type RiskTier,
  type RouteRequest,
  type RoutingState,
  type TenantId,
} from '@heimdall/contracts';
import {
  choiceTop1,
  PROJECTOR_SPEC,
  PROVISIONAL_THRESHOLDS,
  RUBRICS,
  thresholdsFor,
  type ChoiceAnswer,
  type ClassifierThresholds,
  type NoulAnswer,
} from '../domain/semantic.js';
import { requiredModalities } from '../../selection/public.js';
import { createFeatureCache, type FeatureCache } from './cache.js';

/**
 * Provisional Noul affirmation threshold in force until T042's calibration
 * replaces it. Kept as an exported alias of {@link PROVISIONAL_THRESHOLDS}.
 */
export const PROVISIONAL_NOUL_THRESHOLD = PROVISIONAL_THRESHOLDS.noulThreshold;

/**
 * Provisional uncertainty band half-width around the threshold. Judgments
 * landing inside the band are successful but uncertain, so continuity
 * retains instead of flipping on a near-balanced response. T042 calibrates
 * the real policy; until then the band is explicit, not hidden.
 */
export const PROVISIONAL_UNCERTAINTY_MARGIN = PROVISIONAL_THRESHOLDS.uncertaintyMargin;

/** Stages of semantic work; the bound is one. */
export type StageCount = 0 | 1;

export interface JudgeQuestion {
  readonly name: string;
  readonly kind: 'noul' | 'choice' | 'score';
  readonly instructions: string;
  readonly options?: string[];
  readonly levels?: string[];
  readonly rubricVersion: string;
}

export interface JudgeTokenEstimates {
  readonly stateTokens: number;
  readonly longestQuestionTokens: number;
  readonly totalTokens: number;
}

export type JudgeOutcome =
  | {
      readonly ok: true;
      readonly result: {
        readonly answers: Record<string, NoulAnswer | ChoiceAnswer>;
        readonly model: string;
        readonly usage: { readonly inputTokens: number; readonly outputTokens: number };
      };
    }
  | { readonly ok: false; readonly error: HeimdallError };

/**
 * Replaceable semantic-judge signature, structurally compatible with the Jev
 * adapter's judge (proven by test). Only the answer subset used here appears.
 */
export type JudgeFn = (
  state: string,
  questions: JudgeQuestion[],
  tokens: JudgeTokenEstimates,
  opts: { signal: AbortSignal; deadlineAtMs: number; now: () => number },
) => Promise<JudgeOutcome>;

export interface FeatureBundle {
  readonly continues: boolean;
  readonly uncertain: boolean;
  /** Mapped continuity probability, or null when degraded. Retained for audit and calibration. */
  readonly continuityProbability: number | null;
  /** Classifier attribution for cost auditing. Null when degraded; persisted with the bundle otherwise. */
  readonly classifier: {
    readonly model: string;
    readonly inputTokens: number;
    readonly outputTokens: number;
  } | null;
  /**
   * Decision-threshold artifact behind the mapped booleans (provisional-v1 or
   * a calibrated artifact). Cache keys bind it, and the report carries it so
   * decisions can be traced to the exact interpretation policy.
   */
  readonly thresholdsVersion: string;
  readonly intent: string;
  readonly riskEscalated: boolean;
  readonly declaredRisk: RiskTier;
  readonly toolNeed: boolean;
  readonly searchNeed: boolean;
  readonly retrievalNeed: boolean;
  readonly generationNeed: boolean;
  readonly outputCategory: string;
  readonly modalities: string[];
  readonly degraded: boolean;
  readonly fromCache: boolean;
  readonly stagesUsed: StageCount;
  readonly jevCalls: number;
  readonly cacheHits: 0 | 1;
  readonly questionsAsked: string[];
}

export interface UnderstandInputs {
  readonly request: RouteRequest;
  readonly priorState?: RoutingState;
  readonly tenantId: TenantId;
  readonly policy: PolicyRule;
  readonly classifierEndpoints: { regions: string[]; providers: string[] };
  /** Judge identity for cache keys (for example the adapter pinned model). Callers provide it. */
  readonly judgeVersion: string;
  /**
   * Decision thresholds for the semantic-to-boolean mapping. Defaults to
   * {@link PROVISIONAL_THRESHOLDS}; the calibration artifact from T042
   * (validated against the current model/projector/rubric binding) replaces
   * it. Never widens policy: thresholds only decide affirmation and
   * uncertainty.
   */
  readonly thresholds?: ClassifierThresholds;
  readonly estimateTokens: (text: string) => number;
  readonly cache: FeatureCache<FeatureBundle>;
  readonly judge: JudgeFn;
  readonly signal: AbortSignal;
  readonly deadlineAtMs: number;
  readonly now: () => number;
}

export interface ProjectedState {
  readonly text: string;
  readonly omittedBinaries: number;
  readonly estimatedTokens: number;
}

const RECENT_TURNS = 10;

/** Project compact text-only state. Binaries become placeholders; refs and bytes never cross. */
export function projectState(
  request: RouteRequest,
  priorState: RoutingState | undefined,
  estimateTokens: (text: string) => number,
): ProjectedState {
  const lines: string[] = [];
  let omittedBinaries = 0;
  if (priorState) lines.push(`objective: ${priorState.objective}`);
  const messages = request.messages.slice(-RECENT_TURNS);
  for (const message of messages) {
    const parts: string[] = [];
    for (const block of message.content) {
      if (block.type === 'text') parts.push(block.text);
      else {
        parts.push(`[${block.type}]`);
        omittedBinaries += 1;
      }
    }
    lines.push(`${message.role}: ${parts.join(' ')}`);
  }
  if (request.toolSelection?.enabled === true) {
    const ids = (request.toolSelection.catalog ?? []).map((tool) => tool.id);
    if (ids.length > 0) lines.push(`tools: ${ids.join(',')}`);
  }
  const text = lines.join('\n');
  return { text, omittedBinaries, estimatedTokens: estimateTokens(text) };
}

function tokenBucket(tokens: number): string {
  if (tokens < 1000) return 'xs';
  if (tokens < 4000) return 's';
  if (tokens < 8000) return 'm';
  return 'l';
}

function safeDefaultBundle(
  request: RouteRequest,
  policy: PolicyRule,
  fromCache: boolean,
  thresholdsVersion: string,
): FeatureBundle {
  return {
    continues: true,
    uncertain: true,
    continuityProbability: null,
    classifier: null,
    thresholdsVersion,
    intent: 'other',
    riskEscalated: false,
    declaredRisk: policy.riskMinimum,
    toolNeed: false,
    searchNeed: false,
    retrievalNeed: false,
    generationNeed: request.applicationProfile === 'coding-agent',
    outputCategory: 'other',
    modalities: requiredModalities(request),
    degraded: true,
    fromCache,
    stagesUsed: 0,
    jevCalls: 0,
    cacheHits: fromCache ? 1 : 0,
    questionsAsked: [],
  };
}

function classifierEgressAllowed(
  policy: PolicyRule,
  endpoints: { regions: string[]; providers: string[] },
): boolean {
  // Empty endpoint metadata establishes nothing: unknown destinations fail
  // closed rather than passing a vacuous subset check.
  if (endpoints.regions.length === 0 || endpoints.providers.length === 0) return false;
  return (
    endpoints.regions.every((region) => policy.classifierEgress.regions.includes(region)) &&
    endpoints.providers.every((provider) => policy.classifierEgress.providers.includes(provider))
  );
}

function buildBatchA(objective: string): JudgeQuestion[] {
  const questions: JudgeQuestion[] = [];
  for (const entry of RUBRICS) {
    if (entry.batch !== 'A') continue;
    const instructions = `${entry.criteria} Context: ${objective}`;
    if (entry.kind === 'noul') {
      questions.push({
        name: entry.name,
        kind: 'noul',
        instructions,
        rubricVersion: entry.version,
      });
    } else if (entry.kind === 'choice' && entry.options) {
      questions.push({
        name: entry.name,
        kind: 'choice',
        instructions,
        options: [...entry.options],
        rubricVersion: entry.version,
      });
    }
  }
  return questions;
}

function asNoul(answer: NoulAnswer | ChoiceAnswer | undefined): NoulAnswer | undefined {
  if (!answer || !('probability' in answer)) return undefined;
  return answer as NoulAnswer;
}

function asChoice(answer: NoulAnswer | ChoiceAnswer | undefined): ChoiceAnswer | undefined {
  if (!answer || !('distribution' in answer)) return undefined;
  return answer as ChoiceAnswer;
}

function affirmed(answer: NoulAnswer | undefined, threshold: number): boolean {
  return answer !== undefined && answer.probability >= threshold;
}

/**
 * Understand one request: deterministic facts plus at most one semantic
 * stage, with degradation that never relaxes hard policy.
 */
export async function understand(inputs: UnderstandInputs): Promise<FeatureBundle> {
  const thresholds = inputs.thresholds ?? PROVISIONAL_THRESHOLDS;
  const projected = projectState(inputs.request, inputs.priorState, inputs.estimateTokens);
  const modalities = requiredModalities(inputs.request);
  if (!classifierEgressAllowed(inputs.policy, inputs.classifierEndpoints)) {
    return {
      ...safeDefaultBundle(inputs.request, inputs.policy, false, thresholds.version),
      modalities,
    };
  }
  // A cancelled caller needs nothing: degrade without spending a judgment.
  if (inputs.signal.aborted) {
    return {
      ...safeDefaultBundle(inputs.request, inputs.policy, false, thresholds.version),
      modalities,
    };
  }

  const toolCatalog = inputs.request.toolSelection?.catalog ?? [];
  const key = {
    tenantScope: inputs.tenantId,
    inputDigest: digestCanonical({
      messages: inputs.request.messages,
      routingState: inputs.priorState ?? null,
      tools: toolCatalog.map((tool) => [tool.id, tool.version]),
    }),
    contextBucket: tokenBucket(projected.estimatedTokens),
    projectorVersion: PROJECTOR_SPEC.version,
    rubricVersions: RUBRICS.map((entry) => `${entry.name}:${entry.version}`).join(','),
    // Interpretation policy: a recalibration changes mapped booleans, so
    // cached bundles key on the exact threshold artifact, not just the judge.
    thresholdsVersion: thresholds.version,
    policyDigest: digestCanonical({
      riskMinimum: inputs.policy.riskMinimum,
      quality: inputs.policy.quality.reference,
    }),
    toolSelectionEnabled: inputs.request.toolSelection?.enabled ?? false,
    toolCatalogDigest: digestCanonical(toolCatalog.map((tool) => [tool.id, tool.version])),
    judgeVersion: inputs.judgeVersion,
  };

  let servedFromCache = true;
  let computed: FeatureBundle | null;
  try {
    computed = await inputs.cache.getOrCompute(
      key,
      async () => {
        servedFromCache = false;
        const questions = buildBatchA(inputs.priorState?.objective ?? 'new work');
        const longestQuestionTokens = questions.reduce(
          (max, question) => Math.max(max, inputs.estimateTokens(question.instructions)),
          0,
        );
        const outcome = await inputs.judge(
          projected.text,
          questions,
          {
            stateTokens: projected.estimatedTokens,
            longestQuestionTokens,
            totalTokens:
              projected.estimatedTokens +
              questions.reduce((sum, q) => sum + inputs.estimateTokens(q.instructions), 0),
          },
          { signal: inputs.signal, deadlineAtMs: inputs.deadlineAtMs, now: inputs.now },
        );
        if (!outcome.ok) return { ok: false as const };
        const bundle = mapToBundle(inputs, thresholds, modalities, questions, outcome.result);
        if (!bundle) return { ok: false as const };
        return { ok: true as const, value: bundle };
      },
      inputs.signal,
    );
  } catch (error) {
    // A caller that went away propagates cancellation; anything else
    // degrades safely. Loader-reported failures arrive as null below.
    if (inputs.signal.aborted) throw error;
    return {
      ...safeDefaultBundle(inputs.request, inputs.policy, false, thresholds.version),
      modalities,
    };
  }
  if (!computed) {
    return {
      ...safeDefaultBundle(inputs.request, inputs.policy, false, thresholds.version),
      modalities,
    };
  }
  if (servedFromCache) {
    return { ...computed, fromCache: true, cacheHits: 1, stagesUsed: 0, jevCalls: 0 };
  }
  return computed;
}

function mapToBundle(
  inputs: UnderstandInputs,
  thresholds: ClassifierThresholds,
  modalities: string[],
  questions: JudgeQuestion[],
  result: {
    answers: Record<string, NoulAnswer | ChoiceAnswer>;
    model: string;
    usage: { inputTokens: number; outputTokens: number };
  },
): FeatureBundle | undefined {
  const answers = result.answers;
  const continuity = asNoul(answers['continuity']);
  const intent = asChoice(answers['intent']);
  const risk = asNoul(answers['riskEscalation']);
  const toolNeed = asNoul(answers['toolNeed']);
  const searchNeed = asNoul(answers['searchNeed']);
  const retrievalNeed = asNoul(answers['retrievalNeed']);
  const generationNeed = asNoul(answers['generationNeed']);
  const outputCategory = asChoice(answers['outputCategory']);
  if (
    !continuity ||
    !intent ||
    !risk ||
    !toolNeed ||
    !searchNeed ||
    !retrievalNeed ||
    !generationNeed ||
    !outputCategory
  ) {
    return undefined;
  }
  const continuityThreshold = thresholdsFor(thresholds, 'continuity');
  return {
    continues: affirmed(continuity, continuityThreshold.threshold),
    uncertain:
      Math.abs(continuity.probability - continuityThreshold.threshold) < continuityThreshold.margin,
    continuityProbability: continuity.probability,
    thresholdsVersion: thresholds.version,
    intent: choiceTop1(intent) ?? 'other',
    riskEscalated: affirmed(risk, thresholdsFor(thresholds, 'riskEscalation').threshold),
    declaredRisk: inputs.policy.riskMinimum,
    toolNeed: affirmed(toolNeed, thresholdsFor(thresholds, 'toolNeed').threshold),
    searchNeed: affirmed(searchNeed, thresholdsFor(thresholds, 'searchNeed').threshold),
    retrievalNeed: affirmed(retrievalNeed, thresholdsFor(thresholds, 'retrievalNeed').threshold),
    generationNeed: affirmed(generationNeed, thresholdsFor(thresholds, 'generationNeed').threshold),
    outputCategory: choiceTop1(outputCategory) ?? 'other',
    modalities,
    classifier: {
      model: result.model,
      inputTokens: result.usage.inputTokens,
      outputTokens: result.usage.outputTokens,
    },
    degraded: false,
    fromCache: false,
    stagesUsed: 1,
    jevCalls: 1,
    cacheHits: 0,
    questionsAsked: questions.map((question) => question.name),
  };
}
