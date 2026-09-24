// G7 batching review evidence (T042). The starred decision asked for the
// actual dependency graph and measured latency/cost before batching is relied
// on. This suite pins the graph facts and the token accounting:
//
// - Batch A questions read only the shared projected state (plus request
//   fields), carry no within-batch dependencies, and therefore share one
//   identical input; batching them is an equivalence-preserving change.
// - Batch B (tool relevance) consumes batch-A output plus a code-built
//   shortlist and is parameterized per tool: it is a dependent stage, never
//   sent in the batch-A call and never run concurrently with it.
// - The service asks exactly the batch-A set in exactly one judge call; the
//   batched token total is measured, and the sequential counterfactual is
//   computed exactly (N × state + Σ questions) rather than assumed.
import { describe, expect, it } from 'vitest';
import { expectTypeOf } from 'vitest';
import type { PolicyRule, RouteRequest } from '@heimdall/contracts';
import {
  createFeatureCache,
  fitsClassifierBudget,
  planBatches,
  RUBRICS,
  understand,
  validateRegistry,
  type ChoiceAnswer,
  type FeatureBundle,
  type JudgeFn,
  type JudgeQuestion,
  type JudgeTokenEstimates,
  type NoulAnswer,
} from '../src/modules/understanding/public.js';

function policy(): PolicyRule {
  return {
    allowlist: [],
    quality: { reference: 'test-baseline', maxRegression: '0.05' },
    latency: { maxP99Ms: 30000 },
    reliability: { minSuccessRate: '0.99' },
    riskMinimum: 'standard',
    egress: { regions: ['region-1'], providers: ['synthetic-hosted-alpha'] },
    classifierEgress: { regions: ['region-1'], providers: ['synthetic-hosted-alpha'] },
    budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
  };
}

function request(): RouteRequest {
  return {
    applicationProfile: 'coding-agent',
    policyRef: 'pol_test000001',
    messages: [{ role: 'user', content: [{ type: 'text', text: 'fix the login bug' }] }],
  };
}

interface RecordedCall {
  readonly questions: readonly JudgeQuestion[];
  readonly tokens: JudgeTokenEstimates;
}

function recordingJudge(answers: Record<string, { probability: number } | { option: string }>): {
  judge: JudgeFn;
  calls: RecordedCall[];
} {
  const calls: RecordedCall[] = [];
  const judge = (async (_state, questions, tokens) => {
    calls.push({ questions, tokens });
    const mapped: Record<string, NoulAnswer | ChoiceAnswer> = {};
    for (const question of questions) {
      const answer = answers[question.name];
      if (!answer) {
        return {
          ok: false,
          error: { code: 'CLASSIFIER_UNAVAILABLE', message: 'missing', retryable: true },
        } as const;
      }
      mapped[question.name] =
        'probability' in answer
          ? { question: question.name, probability: answer.probability }
          : {
              question: question.name,
              distribution: [{ option: answer.option, probability: 1 }],
            };
    }
    return {
      ok: true,
      result: {
        answers: mapped,
        model: 'test-judge-model',
        usage: { inputTokens: 1, outputTokens: 1 },
      },
    };
  }) as JudgeFn;
  return { judge, calls };
}

function answers(): Record<string, { probability: number } | { option: string }> {
  return {
    continuity: { probability: 0.9 },
    intent: { option: 'bug-fix' },
    riskEscalation: { probability: 0.1 },
    toolNeed: { probability: 0.9 },
    searchNeed: { probability: 0.1 },
    retrievalNeed: { probability: 0.1 },
    generationNeed: { probability: 0.9 },
    outputCategory: { option: 'code' },
  };
}

const BATCH_A = RUBRICS.filter((entry) => entry.batch === 'A').map((entry) => entry.name);
const BATCH_B = RUBRICS.filter((entry) => entry.batch === 'B').map((entry) => entry.name);

describe('G7 dependency graph', () => {
  it('keeps every batch-A question free of within-batch and tool dependencies', () => {
    expect(validateRegistry(RUBRICS)).toEqual([]);
    for (const entry of RUBRICS.filter((candidate) => candidate.batch === 'A')) {
      for (const dependency of entry.requires) {
        expect(dependency, `${entry.name} depends on ${dependency}`).toBe('request');
      }
      for (const field of entry.inputFields) {
        expect(
          [
            'messages',
            'routingState',
            'declaredImportance',
            'toolSelection.enabled',
            'outputSchema',
          ],
          `${entry.name} reads ${field}`,
        ).toContain(field);
      }
    }
  });

  it('grounds the dependent batch in batch-A output plus a code-built shortlist', () => {
    const plan = planBatches(RUBRICS);
    expect(plan.batchA).toEqual(BATCH_A);
    expect(plan.batchB).toEqual(BATCH_B);
    const toolRelevance = RUBRICS.find((entry) => entry.name === 'toolRelevance');
    expect(toolRelevance).toMatchObject({ batch: 'B', parameterizedBy: 'toolId' });
    expect(toolRelevance?.requires).toEqual(expect.arrayContaining(['catalog', 'batchA.toolNeed']));
    // Unknown tool relevance excludes unless the tool is essential, so the
    // dependent stage can never remove an essential tool.
    expect(toolRelevance?.unknownPath).toContain('essential');
  });

  it('asks exactly the batch-A set in one call, never the dependent batch', async () => {
    const toolRequest: RouteRequest = {
      ...request(),
      toolSelection: {
        enabled: true,
        catalog: [
          {
            id: 'search',
            description: 'Search code',
            inputSchema: { type: 'object' },
            sideEffect: 'read',
            version: 'v1',
            essential: false,
          },
        ],
      },
    };
    const { judge, calls } = recordingJudge(answers());
    const cache = createFeatureCache<FeatureBundle>({
      maxEntries: 10,
      maxBytes: 1 << 20,
      ttlMs: 60000,
    });
    const bundle = await understand({
      request: toolRequest,
      tenantId: 'ten_test000001',
      policy: policy(),
      classifierEndpoints: { regions: ['region-1'], providers: ['synthetic-hosted-alpha'] },
      judgeVersion: 'test-judge:v1',
      estimateTokens: (text) => Math.ceil(text.length / 4),
      cache,
      judge,
      signal: new AbortController().signal,
      deadlineAtMs: 60000,
      now: () => 0,
    });
    expect(bundle.degraded).toBe(false);
    expect(calls).toHaveLength(1);
    expect(calls[0]?.questions.map((question) => question.name)).toEqual(BATCH_A);
    for (const question of calls[0]?.questions ?? []) {
      expect(BATCH_B).not.toContain(question.name);
    }
    expect(bundle.questionsAsked).toEqual(BATCH_A);
    expect(bundle.stagesUsed).toBe(1);
    expect(bundle.jevCalls).toBe(1);
  });
});

describe('G7 cost accounting', () => {
  it('measures the batched total and computes the sequential counterfactual exactly', async () => {
    const { judge, calls } = recordingJudge(answers());
    const cache = createFeatureCache<FeatureBundle>({
      maxEntries: 10,
      maxBytes: 1 << 20,
      ttlMs: 60000,
    });
    const estimateTokens = (text: string): number => Math.ceil(text.length / 4);
    await understand({
      request: request(),
      tenantId: 'ten_test000001',
      policy: policy(),
      classifierEndpoints: { regions: ['region-1'], providers: ['synthetic-hosted-alpha'] },
      judgeVersion: 'test-judge:v1',
      estimateTokens,
      cache,
      judge,
      signal: new AbortController().signal,
      deadlineAtMs: 60000,
      now: () => 0,
    });
    const recorded = calls[0];
    expect(recorded).toBeDefined();
    if (recorded === undefined) return;
    const questionTokens = recorded.questions.map((question) =>
      estimateTokens(question.instructions),
    );
    const sumQuestions = questionTokens.reduce((sum, value) => sum + value, 0);
    const stateTokens = recorded.tokens.stateTokens;

    // The service passes the exact batched accounting, not an estimate of it.
    expect(recorded.tokens.totalTokens).toBe(stateTokens + sumQuestions);
    expect(recorded.tokens.longestQuestionTokens).toBe(Math.max(...questionTokens));
    expect(recorded.tokens.totalTokens).toBeLessThanOrEqual(8000);

    // Sequential counterfactual: every question would pay the state again.
    const sequentialTokens = stateTokens * questionTokens.length + sumQuestions;
    const sequentialRequests = questionTokens.length;
    expect(sequentialRequests).toBe(BATCH_A.length);
    expect(sequentialRequests).toBeGreaterThan(1);
    expect(sequentialTokens).toBeGreaterThan(recorded.tokens.totalTokens);
    // Batched and sequential parity where inputs are equivalent: the shared
    // state is counted once per question either way.
    expect(sequentialTokens - recorded.tokens.totalTokens).toBe(
      stateTokens * (sequentialRequests - 1),
    );

    // Both forms fit the classifier budget here; the accounting is what the
    // review records, and it is exact integer math.
    expect(fitsClassifierBudget(stateTokens, questionTokens)).toBe(true);
    // A sequential run would pay the shared state on every call; each such
    // call still fits per-call, so the difference is aggregate spend (and
    // latency), not a budget breach.
    expect(questionTokens.every((tokens) => fitsClassifierBudget(stateTokens, [tokens]))).toBe(
      true,
    );
  });

  it('pins the JudgeFn token-estimate contract the accounting rides on', () => {
    expectTypeOf<Parameters<JudgeFn>[2]>().toEqualTypeOf<JudgeTokenEstimates>();
  });
});
