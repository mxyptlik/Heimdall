// TypeSafe Jev adapter (T025). The ONLY module that imports
// `@typesafe-ai/sdk` (enforced by the boundary checker). Everything else
// consumes the T008 port shapes produced here. Pinned versions (verified
// 2026-09-22 against https://docs.typesafe.ai/models and SDK 0.6.0 types):
// SDK `@typesafe-ai/sdk@0.6.0`, model `jev-1.13.0` (explicit versioned ID,
// never the moving `jev-latest` alias), $0.042/MTok input, free output,
// 64k total / 32k state-plus-longest-question budgets, text-only input.
// The live rate limits adjust dynamically; with SDK retries disabled below,
// 429s surface as CLASSIFIER_UNAVAILABLE for the caller to handle.
//
// Safety rules: SDK logLevel forced off (debug/info log request bodies
// UNREDACTED upstream); SDK retries forced to zero so one gateway attempt is
// one HTTP attempt; the per-attempt SDK timeout never exceeds the remaining
// total deadline; raw state/question text never enters errors or telemetry.
import { TypeSafeClient, choice, noul, score } from '@typesafe-ai/sdk';
import { makeError, type HeimdallError } from '@heimdall/contracts';
import { ENGINE_SPEC } from '../domain/semantic.js';
import type { ChoiceAnswer, NoulAnswer, ScoreAnswer } from '../domain/semantic.js';

/** Pinned Jev model: explicit versioned ID, never a moving alias. */
export const PINNED_JEV_MODEL = ENGINE_SPEC.pinnedModel;

/** Sanity ceiling for state text (~4 chars/token at the 64k budget). Token bounds stay authoritative. */
export const STATE_MAX_CHARS = 256000;

export interface JevQuestionInput {
  readonly name: string;
  readonly kind: 'noul' | 'choice' | 'score';
  readonly instructions: string;
  readonly options?: string[];
  readonly levels?: string[];
  readonly rubricVersion: string;
}

export interface JevTokenEstimates {
  readonly stateTokens: number;
  readonly longestQuestionTokens: number;
  readonly totalTokens: number;
}

export interface JevJudgeResult {
  readonly answers: Record<string, NoulAnswer | ChoiceAnswer | ScoreAnswer>;
  /** Actual model version reported by the service. */
  readonly model: string;
  readonly usage: { inputTokens: number; outputTokens: number };
}

export type JevJudgeOutcome =
  | { readonly ok: true; readonly result: JevJudgeResult }
  | { readonly ok: false; readonly error: HeimdallError };

export interface JevAdapterConfig {
  readonly apiKey: string;
  readonly model?: string;
  readonly fetchImpl?: typeof fetch;
  /** Per-attempt SDK timeout ceiling. Defaults to the documented 10s. */
  readonly sdkTimeoutMs?: number;
}

export interface JudgeOptions {
  readonly signal: AbortSignal;
  readonly deadlineAtMs: number;
  readonly now: () => number;
}

function invalidRequest(message: string): JevJudgeOutcome {
  return { ok: false, error: makeError('INVALID_REQUEST', message) };
}

function unavailable(message: string): JevJudgeOutcome {
  return { ok: false, error: makeError('CLASSIFIER_UNAVAILABLE', message) };
}

function isNonEmptyString(value: unknown, maxLength: number): value is string {
  return typeof value === 'string' && value.length > 0 && value.length <= maxLength;
}

/** Build SDK questions from validated port inputs. Returns undefined on any violation. */
function buildQuestions(
  inputs: JevQuestionInput[],
):
  | Record<string, ReturnType<typeof noul> | ReturnType<typeof choice> | ReturnType<typeof score>>
  | undefined {
  const questions: Record<
    string,
    ReturnType<typeof noul> | ReturnType<typeof choice> | ReturnType<typeof score>
  > = {};
  const names = new Set<string>();
  for (const input of inputs) {
    if (!isNonEmptyString(input.name, 128) || names.has(input.name)) return undefined;
    names.add(input.name);
    if (!isNonEmptyString(input.instructions, 32000)) return undefined;
    if (!isNonEmptyString(input.rubricVersion, 32)) return undefined;
    if (input.kind === 'noul') {
      questions[input.name] = noul(input.instructions);
    } else if (input.kind === 'choice') {
      const options = input.options;
      if (!options || options.length < 2 || options.length > ENGINE_SPEC.choiceMaxOptions) {
        return undefined;
      }
      if (options.some((option) => !isNonEmptyString(option, 256))) return undefined;
      questions[input.name] = choice(
        input.instructions,
        Object.fromEntries(options.map((option) => [option, null])),
      );
    } else if (input.kind === 'score') {
      const levels = input.levels;
      if (
        !levels ||
        levels.length < ENGINE_SPEC.scoreMinLevels ||
        levels.length > ENGINE_SPEC.scoreMaxLevels
      ) {
        return undefined;
      }
      if (levels.some((level) => !isNonEmptyString(level, 1024))) return undefined;
      questions[input.name] = score(input.instructions, levels as [string, string, ...string[]]);
    } else {
      return undefined;
    }
  }
  if (names.size === 0) return undefined;
  return questions;
}

function isFiniteProbability(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 1;
}

function mapAnswer(
  name: string,
  kind: JevQuestionInput['kind'],
  allowed: string[] | undefined,
  raw: unknown,
): NoulAnswer | ChoiceAnswer | ScoreAnswer | undefined {
  if (typeof raw !== 'object' || raw === null) return undefined;
  const record = raw as Record<string, unknown>;
  if (kind === 'noul') {
    if (record['type'] !== 'noul' || !isFiniteProbability(record['noul'])) return undefined;
    return { question: name, probability: record['noul'] };
  }
  if (record['type'] !== kind) return undefined;
  const probabilities = record['probabilities'];
  if (typeof probabilities !== 'object' || probabilities === null) return undefined;
  const entries = Object.entries(probabilities as Record<string, unknown>);
  if (entries.length === 0 || entries.length > ENGINE_SPEC.choiceMaxOptions) return undefined;
  const distribution: { option: string; probability: number }[] = [];
  let total = 0;
  for (const [option, probability] of entries) {
    if (!isFiniteProbability(probability)) return undefined;
    if (allowed && !allowed.includes(option)) return undefined;
    distribution.push({ option, probability });
    total += probability;
  }
  if (Math.abs(total - 1) > 1e-6) return undefined;
  if (kind === 'choice') return { question: name, distribution };
  return { question: name, distribution };
}

export function createJevAdapter(config: JevAdapterConfig) {
  const model = config.model ?? PINNED_JEV_MODEL;
  const sdkTimeoutMs = config.sdkTimeoutMs ?? ENGINE_SPEC.sdkTimeoutMs;
  const client = new TypeSafeClient({
    apiKey: config.apiKey,
    defaultModel: model,
    logLevel: 'off',
    retry: { maxRetries: 0 },
    ...(config.fetchImpl === undefined ? {} : { fetch: config.fetchImpl }),
  });

  async function judge(
    state: unknown,
    questions: JevQuestionInput[],
    tokens: JevTokenEstimates,
    opts: JudgeOptions,
  ): Promise<JevJudgeOutcome> {
    if (typeof state !== 'string' || state.length === 0 || state.length > STATE_MAX_CHARS) {
      return invalidRequest('classifier state must be non-empty text within bounds');
    }
    for (const count of [tokens.stateTokens, tokens.longestQuestionTokens, tokens.totalTokens]) {
      if (!Number.isInteger(count) || count < 0) {
        return invalidRequest('classifier token estimates must be non-negative integers');
      }
    }
    if (
      tokens.stateTokens + tokens.longestQuestionTokens >
        ENGINE_SPEC.maxStatePlusLongestQuestionTokens ||
      tokens.totalTokens > ENGINE_SPEC.maxTotalTokens ||
      tokens.totalTokens > ENGINE_SPEC.workingBudgetTokens
    ) {
      return invalidRequest('classifier input exceeds Jev context bounds');
    }
    const built = buildQuestions(questions);
    if (!built) return invalidRequest('classifier questions fail port validation');

    const remaining = opts.deadlineAtMs - opts.now();
    if (!(remaining > 0)) {
      return { ok: false, error: makeError('DEADLINE_EXCEEDED', 'classifier deadline passed') };
    }
    const perAttempt = Math.min(sdkTimeoutMs, remaining);
    const timeoutSignal = AbortSignal.timeout(perAttempt);
    const combined = AbortSignal.any([opts.signal, timeoutSignal]);

    let response: Awaited<ReturnType<TypeSafeClient['systemOne']>>;
    try {
      response = await client.systemOne(
        { state, questions: built, model },
        { signal: combined, timeout: perAttempt, retry: { maxRetries: 0 } },
      );
    } catch (error) {
      if (opts.signal.aborted) {
        return { ok: false, error: makeError('CANCELLED', 'classifier call cancelled') };
      }
      const name = (error as { name?: string }).name ?? '';
      if (name.includes('Timeout') || name.includes('Abort')) {
        return { ok: false, error: makeError('DEADLINE_EXCEEDED', 'classifier attempt timed out') };
      }
      return unavailable('classifier transport failed');
    }

    if (typeof response.model !== 'string' || response.model.length === 0) {
      return unavailable('classifier omitted model identity');
    }
    const usage = response.usage as { input_tokens?: unknown; output_tokens?: unknown } | undefined;
    if (
      !usage ||
      !Number.isInteger(usage.input_tokens) ||
      (usage.input_tokens as number) < 0 ||
      !Number.isInteger(usage.output_tokens) ||
      (usage.output_tokens as number) < 0
    ) {
      return unavailable('classifier omitted valid usage');
    }
    const answers: Record<string, NoulAnswer | ChoiceAnswer | ScoreAnswer> = {};
    const asked = new Map(questions.map((q) => [q.name, q]));
    const received = (response.answers ?? {}) as Record<string, unknown>;
    for (const [name, raw] of Object.entries(received)) {
      const spec = asked.get(name);
      if (!spec) return unavailable('classifier answered an unasked question');
      const allowed =
        spec.kind === 'choice'
          ? spec.options
          : spec.kind === 'score'
            ? spec.levels?.map((_, index) => String(index))
            : undefined;
      const mapped = mapAnswer(name, spec.kind, allowed, raw);
      if (!mapped) return unavailable('classifier answer failed validation');
      answers[name] = mapped;
    }
    for (const askedName of asked.keys()) {
      if (!(askedName in answers)) return unavailable('classifier omitted an answer');
    }
    return {
      ok: true,
      result: {
        answers,
        model: response.model,
        usage: {
          inputTokens: usage.input_tokens as number,
          outputTokens: usage.output_tokens as number,
        },
      },
    };
  }

  return { judge, pinnedModel: model };
}

export type JevAdapter = ReturnType<typeof createJevAdapter>;
