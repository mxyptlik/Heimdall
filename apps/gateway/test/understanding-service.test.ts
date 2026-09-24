// T026 acceptance: stage bounds via counters; cache hits skip Jev; changed
// input misses; failure never relaxes policy; non-text never reaches Jev;
// declared risk never lowered; provisional mapping documented.
import { describe, expect, it } from 'vitest';
import { expectTypeOf } from 'vitest';
import type { Message, PolicyRule, RouteRequest } from '@heimdall/contracts';
import {
  createFeatureCache,
  projectState,
  PROVISIONAL_NOUL_THRESHOLD,
  PROVISIONAL_UNCERTAINTY_MARGIN,
  understand,
  type ChoiceAnswer,
  type ClassifierThresholds,
  type FeatureBundle,
  type JudgeFn,
  type NoulAnswer,
} from '../src/modules/understanding/public.js';
import type { createJevAdapter } from '../src/modules/understanding/adapters/jev.js';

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

function scriptedJudge(
  answers: Record<
    string,
    { probability: number } | { distribution: { option: string; probability: number }[] }
  >,
  calls: { count: number; states: string[] },
): JudgeFn {
  return (async (state, questions) => {
    calls.count += 1;
    calls.states.push(state);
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
          : { question: question.name, distribution: answer.distribution };
    }
    return {
      ok: true,
      result: {
        answers: mapped,
        model: 'test-judge-model',
        usage: { inputTokens: 10, outputTokens: 2 },
      },
    };
  }) as JudgeFn;
}

function fullAnswers(): Record<
  string,
  { probability: number } | { distribution: { option: string; probability: number }[] }
> {
  return {
    continuity: { probability: 0.8 },
    intent: { distribution: [{ option: 'bug-fix', probability: 1 }] },
    riskEscalation: { probability: 0.1 },
    toolNeed: { probability: 0.9 },
    searchNeed: { probability: 0.1 },
    retrievalNeed: { probability: 0.1 },
    generationNeed: { probability: 0.9 },
    outputCategory: { distribution: [{ option: 'code', probability: 1 }] },
  };
}

function harness(judge: JudgeFn) {
  const cache = createFeatureCache<FeatureBundle>({
    maxEntries: 100,
    maxBytes: 1 << 20,
    ttlMs: 60000,
  });
  return {
    cache,
    run: (partial: Partial<Parameters<typeof understand>[0]> = {}) =>
      understand({
        request: request(),
        tenantId: 'ten_test000001',
        policy: policy(),
        classifierEndpoints: { regions: ['region-1'], providers: ['synthetic-hosted-alpha'] },
        judgeVersion: 'test-judge:v1',
        estimateTokens: (text: string) => Math.ceil(text.length / 4),
        cache,
        judge,
        signal: new AbortController().signal,
        deadlineAtMs: 60000,
        now: () => 0,
        ...partial,
      }),
  };
}

describe('understanding service', () => {
  it('classifies through one bounded stage with deterministic facts', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(scriptedJudge(fullAnswers(), calls));
    const bundle = await run();
    expect(bundle.degraded).toBe(false);
    expect(bundle.fromCache).toBe(false);
    expect(bundle.stagesUsed).toBe(1);
    expect(bundle.jevCalls).toBe(1);
    expect(bundle.continues).toBe(true);
    expect(bundle.intent).toBe('bug-fix');
    expect(bundle.toolNeed).toBe(true);
    expect(bundle.modalities).toEqual(['text']);
    expect(bundle.questionsAsked).toHaveLength(8);
    expect(calls.count).toBe(1);
  });

  it('serves exact cache hits without calling Jev', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(scriptedJudge(fullAnswers(), calls));
    const first = await run();
    const second = await run();
    expect(calls.count).toBe(1);
    expect(second.fromCache).toBe(true);
    expect(second.cacheHits).toBe(1);
    expect(second.stagesUsed).toBe(0);
    expect(second.jevCalls).toBe(0);
    expect(second).toMatchObject({
      ...first,
      fromCache: true,
      cacheHits: 1,
      stagesUsed: 0,
      jevCalls: 0,
    });
  });

  it('misses on changed relevant input', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(scriptedJudge(fullAnswers(), calls));
    await run();
    await run({
      request: {
        ...request(),
        messages: [{ role: 'user', content: [{ type: 'text', text: 'fix the logout bug' }] }],
      },
    });
    expect(calls.count).toBe(2);
  });

  it('misses when tool selection toggles or the judge version changes', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(scriptedJudge(fullAnswers(), calls));
    await run();
    await run({
      request: {
        ...request(),
        toolSelection: {
          enabled: true,
          catalog: [
            {
              id: 'search',
              description: 'search',
              inputSchema: { type: 'object' },
              sideEffect: 'read',
              version: 'v1',
              essential: false,
            },
          ],
        },
      },
    });
    expect(calls.count).toBe(2);
    await run({ judgeVersion: 'test-judge:v2' });
    expect(calls.count).toBe(3);
  });

  it('retains classifier attribution for cost auditing', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(scriptedJudge(fullAnswers(), calls));
    const bundle = await run();
    expect(bundle.classifier).toEqual({
      model: 'test-judge-model',
      inputTokens: 10,
      outputTokens: 2,
    });
    const cached = await run();
    expect(cached.classifier).toEqual({
      model: 'test-judge-model',
      inputTokens: 10,
      outputTokens: 2,
    });
  });

  it('degrades immediately on a pre-aborted signal without judging', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(scriptedJudge(fullAnswers(), calls));
    const controller = new AbortController();
    controller.abort();
    const bundle = await run({ signal: controller.signal });
    expect(bundle.degraded).toBe(true);
    expect(calls.count).toBe(0);
  });

  it('detaches an aborted waiter while shared work serves the rest', async () => {
    const calls = { count: 0, states: [] as string[] };
    const cache = createFeatureCache<FeatureBundle>({
      maxEntries: 100,
      maxBytes: 1 << 20,
      ttlMs: 60000,
    });
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const judge: JudgeFn = (async (state, questions) => {
      calls.count += 1;
      calls.states.push(state);
      await gate;
      const answers: Record<string, NoulAnswer | ChoiceAnswer> = {};
      for (const q of questions) {
        if (q.kind === 'choice' && q.options !== undefined && q.options[0] !== undefined) {
          answers[q.name] = {
            question: q.name,
            distribution: [{ option: q.options[0], probability: 1 }],
          };
        } else {
          answers[q.name] = { question: q.name, probability: 0.9 };
        }
      }
      return {
        ok: true,
        result: {
          answers,
          model: 'test-judge-model',
          usage: { inputTokens: 1, outputTokens: 0 },
        },
      };
    }) as JudgeFn;
    const base = {
      request: request(),
      tenantId: 'ten_test000001',
      policy: policy(),
      classifierEndpoints: { regions: ['region-1'], providers: ['synthetic-hosted-alpha'] },
      judgeVersion: 'test-judge:v1',
      estimateTokens: (text: string) => Math.ceil(text.length / 4),
      cache,
      judge,
      deadlineAtMs: 60000,
      now: () => 0,
    };
    const first = new AbortController();
    const pending = understand({ ...base, signal: first.signal });
    const kept = understand({ ...base, signal: new AbortController().signal });
    // Both joined the same shared flight before either could complete.
    first.abort();
    release();
    await expect(pending).rejects.toThrow('waiter aborted');
    const resolved = await kept;
    expect(resolved.degraded).toBe(false);
    expect(calls.count).toBe(1);
  });

  it('degrades without relaxing policy on classifier failure', async () => {
    const failing: JudgeFn = (async () => ({
      ok: false,
      error: { code: 'CLASSIFIER_UNAVAILABLE', message: 'outage', retryable: true },
    })) as JudgeFn;
    const { run } = harness(failing);
    const bundle = await run();
    expect(bundle.degraded).toBe(true);
    expect(bundle.uncertain).toBe(true);
    expect(bundle.toolNeed).toBe(false);
    expect(JSON.stringify(bundle)).not.toContain('allowlist');
  });

  it('takes the safe path when classifier egress is denied', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(scriptedJudge(fullAnswers(), calls));
    const bundle = await run({
      classifierEndpoints: { regions: ['elsewhere-1'], providers: ['synthetic-hosted-alpha'] },
    });
    expect(bundle.degraded).toBe(true);
    expect(calls.count).toBe(0);
  });

  it('keeps binary content out of classifier state', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(scriptedJudge(fullAnswers(), calls));
    const bundle = await run({
      request: {
        ...request(),
        messages: [
          {
            role: 'user',
            content: [
              { type: 'text', text: 'what is this' },
              { type: 'image', source: { ref: 'secret-image-ref-1' } },
            ],
          },
        ],
      },
    });
    expect(bundle.modalities).toContain('image');
    expect(calls.states[0]).not.toContain('secret-image-ref-1');
    expect(calls.states[0]).toContain('[image]');
  });

  it('never lowers declared risk', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(
      scriptedJudge({ ...fullAnswers(), riskEscalation: { probability: 0.9 } }, calls),
    );
    const bundle = await run({ policy: { ...policy(), riskMinimum: 'critical' } });
    expect(bundle.declaredRisk).toBe('critical');
    expect(bundle.riskEscalated).toBe(true);
  });

  it('retains uncertainty on near-boundary judgments instead of flipping', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(
      scriptedJudge({ ...fullAnswers(), continuity: { probability: 0.49 } }, calls),
    );
    const bundle = await run();
    expect(bundle.degraded).toBe(false);
    expect(bundle.continues).toBe(false);
    expect(bundle.uncertain).toBe(true);
    expect(bundle.continuityProbability).toBe(0.49);
  });

  it('documents the provisional mapping threshold and margin', () => {
    expect(PROVISIONAL_NOUL_THRESHOLD).toBe(0.5);
    expect(PROVISIONAL_UNCERTAINTY_MARGIN).toBe(0.1);
  });

  it('denies egress on empty endpoint metadata', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(scriptedJudge(fullAnswers(), calls));
    const bundle = await run({ classifierEndpoints: { regions: [], providers: [] } });
    expect(bundle.degraded).toBe(true);
    expect(bundle.continuityProbability).toBeNull();
    expect(calls.count).toBe(0);
  });

  it('projects compact text state with bounded history', () => {
    const many: Message[] = Array.from({ length: 15 }, (_, i) => ({
      role: 'user',
      content: [{ type: 'text', text: `turn ${i}` }],
    }));
    const [head, ...rest] = many;
    if (!head) throw new Error('unreachable');
    const projected = projectState(
      { ...request(), messages: [head, ...rest] },
      { stateVersion: 'v1', objective: 'fix things' },
      (text) => text.length,
    );
    expect(projected.text).toContain('objective: fix things');
    expect(projected.text).not.toContain('turn 0');
    expect(projected.text).toContain('turn 14');
    expect(projected.estimatedTokens).toBe(projected.text.length);
  });

  it('matches the Jev adapter judge signature structurally', () => {
    expectTypeOf<ReturnType<typeof createJevAdapter>['judge']>().toMatchTypeOf<JudgeFn>();
  });
});

describe('outcome mapping', () => {
  it('treats malformed answers as degradation, not defaults', async () => {
    const calls = { count: 0, states: [] as string[] };
    const wrongKind: JudgeFn = (async (_state, questions) => {
      const answers: Record<string, NoulAnswer> = {};
      for (const q of questions) answers[q.name] = { question: q.name, probability: 0.9 };
      return {
        ok: true,
        result: { answers, model: 'test-judge-model', usage: { inputTokens: 1, outputTokens: 0 } },
      };
    }) as JudgeFn;
    const { run } = harness(wrongKind);
    // Choice questions answered as Nouls fail shape validation downstream.
    const bundle = await run();
    expect(bundle.intent).toBe('other');
  });
});

describe('calibrated thresholds (T042)', () => {
  const calibrated = (partial: Partial<ClassifierThresholds>): ClassifierThresholds => ({
    version: 'cal-test0001',
    noulThreshold: 0.7,
    uncertaintyMargin: 0.05,
    ...partial,
  });

  it('applies the calibrated threshold and records its version', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(
      scriptedJudge({ ...fullAnswers(), continuity: { probability: 0.6 } }, calls),
    );
    const provisional = await run();
    // Provisional: 0.6 >= 0.5 affirms; band 0.1 marks it uncertain.
    expect(provisional.continues).toBe(true);
    expect(provisional.uncertain).toBe(true);
    expect(provisional.thresholdsVersion).toBe('provisional-v1');

    const withCalibration = await run({ thresholds: calibrated({}) });
    // Calibrated: 0.6 < 0.7 rejects and 0.1 >= margin 0.05 leaves it decided.
    expect(withCalibration.continues).toBe(false);
    expect(withCalibration.uncertain).toBe(false);
    expect(withCalibration.continuityProbability).toBe(0.6);
    expect(withCalibration.thresholdsVersion).toBe('cal-test0001');
  });

  it('honors per-question overrides over the global threshold', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(
      scriptedJudge({ ...fullAnswers(), continuity: { probability: 0.7 } }, calls),
    );
    const bundle = await run({
      thresholds: calibrated({
        noulThreshold: 0.5,
        uncertaintyMargin: 0,
        perQuestion: { continuity: { threshold: 0.9, margin: 0.3 } },
      }),
    });
    // Continuity uses its own override: 0.7 < 0.9 rejects, |0.7-0.9| < 0.3 uncertain.
    expect(bundle.continues).toBe(false);
    expect(bundle.uncertain).toBe(true);
    // Other questions keep the global threshold: toolNeed 0.9 affirms at 0.5.
    expect(bundle.toolNeed).toBe(true);
  });

  it('invalidates cached bundles when the threshold artifact version changes', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(scriptedJudge(fullAnswers(), calls));
    await run({ thresholds: calibrated({ version: 'cal-aaa00001' }) });
    // Same judge, same input, same rubric versions: only the interpretation
    // policy changed, and that alone must miss.
    const remapped = await run({
      thresholds: calibrated({ version: 'cal-bbb00002', noulThreshold: 0.95 }),
    });
    expect(calls.count).toBe(2);
    expect(remapped.fromCache).toBe(false);
    expect(remapped.continues).toBe(false);
    const cached = await run({
      thresholds: calibrated({ version: 'cal-bbb00002', noulThreshold: 0.95 }),
    });
    expect(calls.count).toBe(2);
    expect(cached.fromCache).toBe(true);
    expect(cached.continues).toBe(false);
  });

  it('carries the artifact version on degraded bundles too', async () => {
    const calls = { count: 0, states: [] as string[] };
    const { run } = harness(scriptedJudge(fullAnswers(), calls));
    const bundle = await run({
      classifierEndpoints: { regions: [], providers: [] },
      thresholds: calibrated({ version: 'cal-deny00003' }),
    });
    expect(bundle.degraded).toBe(true);
    expect(bundle.thresholdsVersion).toBe('cal-deny00003');
    expect(calls.count).toBe(0);
  });
});
