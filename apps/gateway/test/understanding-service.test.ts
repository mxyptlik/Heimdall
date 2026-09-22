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
  understand,
  type ChoiceAnswer,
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
    return { ok: true, result: { answers: mapped } };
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

  it('documents the provisional mapping threshold', () => {
    expect(PROVISIONAL_NOUL_THRESHOLD).toBe(0.5);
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
      return { ok: true, result: { answers } };
    }) as JudgeFn;
    const { run } = harness(wrongKind);
    // Choice questions answered as Nouls fail shape validation downstream.
    const bundle = await run();
    expect(bundle.intent).toBe('other');
  });
});
