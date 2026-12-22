// T025 acceptance: fake HTTP transport checks exact payload and abort/retry
// behavior; the pinned model (never the alias) goes on the wire; bounds are
// enforced before dispatch; malformed answers fail without leaking content.
import { describe, expect, it } from 'vitest';
import { createJevAdapter, PINNED_JEV_MODEL } from '../src/modules/understanding/adapters/jev.js';
import type { JevQuestionInput } from '../src/modules/understanding/adapters/jev.js';

const FAKE_KEY = 'test-key-never-a-secret';

interface RecordedCall {
  url: string;
  init: RequestInit;
  body: Record<string, unknown>;
}

function fakeTransport(
  calls: RecordedCall[],
  respond: (body: Record<string, unknown>) => Response,
): typeof fetch {
  return (async (input: string, init?: RequestInit) => {
    const text = typeof init?.body === 'string' ? init.body : '{}';
    const body = JSON.parse(text) as Record<string, unknown>;
    calls.push({ url: input, init: init ?? {}, body });
    return respond(body);
  }) as typeof fetch;
}

function okResponse(payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: { 'content-type': 'application/json' },
  });
}

/** Never-resolving fetch that honors abort like a real transport. */
function hangingFetch(calls: { url: string }[]): typeof fetch {
  return ((input: string, init?: RequestInit) => {
    calls.push({ url: input });
    return new Promise<Response>((_resolve, reject) => {
      init?.signal?.addEventListener(
        'abort',
        () => reject(new DOMException('Aborted', 'AbortError')),
        { once: true },
      );
    });
  }) as typeof fetch;
}

function continuityInput(): JevQuestionInput[] {
  return [
    {
      name: 'continuity',
      kind: 'noul',
      instructions: 'Does the work continue the objective?',
      rubricVersion: 'v1',
    },
  ];
}

const TOKENS = { stateTokens: 100, longestQuestionTokens: 50, totalTokens: 200 };
const OPTS = { signal: new AbortController().signal, deadlineAtMs: 60000, now: () => 0 };

function okPayload() {
  return {
    model: 'jev-1.13.0',
    answers: { continuity: { type: 'noul', noul: 0.7 } },
    usage: { input_tokens: 120, output_tokens: 8 },
  };
}

describe('jev adapter', () => {
  it('sends the pinned model with exact payload shape', async () => {
    const calls: RecordedCall[] = [];
    const adapter = createJevAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeTransport(calls, () => okResponse(okPayload())),
    });
    const outcome = await adapter.judge('compact state', continuityInput(), TOKENS, OPTS);
    expect(outcome.ok).toBe(true);
    if (!outcome.ok) return;
    expect(outcome.result.model).toBe('jev-1.13.0');
    expect(outcome.result.usage).toEqual({ inputTokens: 120, outputTokens: 8 });
    expect(outcome.result.answers['continuity']).toEqual({
      question: 'continuity',
      probability: 0.7,
    });

    expect(calls).toHaveLength(1);
    const call = calls[0];
    if (!call) throw new Error('unreachable');
    expect(call.url).toBe('https://api.typesafe.ai/v1/systemone');
    expect(call.init.method).toBe('POST');
    expect(call.body['model']).toBe(PINNED_JEV_MODEL);
    expect(call.body['model']).not.toBe('jev-latest');
    const questions = call.body['questions'] as Record<string, { type: string }>;
    expect(questions['continuity']?.type).toBe('noul');
    expect(typeof call.body['state']).toBe('string');
  });

  it('maps choice and score answers with full distributions', async () => {
    const calls: RecordedCall[] = [];
    const payload = {
      model: 'jev-1.13.0',
      answers: {
        intent: {
          type: 'choice',
          choice: 'bug-fix',
          confidence: 0.8,
          probabilities: { 'bug-fix': 0.8, other: 0.2 },
        },
        effort: {
          type: 'score',
          score: 1,
          confidence: 0.9,
          legend: { 0: 'trivial', 1: 'small' },
          probabilities: { 0: 0.1, 1: 0.9 },
        },
      },
      usage: { input_tokens: 200, output_tokens: 10 },
    };
    const adapter = createJevAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeTransport(calls, () => okResponse(payload)),
    });
    const outcome = await adapter.judge(
      'state',
      [
        {
          name: 'intent',
          kind: 'choice',
          instructions: 'Pick the family.',
          options: ['bug-fix', 'other'],
          rubricVersion: 'v1',
        },
        {
          name: 'effort',
          kind: 'score',
          instructions: 'Rate the effort.',
          levels: ['trivial', 'small'],
          rubricVersion: 'v1',
        },
      ],
      TOKENS,
      OPTS,
    );
    expect(outcome.ok).toBe(true);
    if (!outcome.ok) return;
    expect(outcome.result.answers['intent']).toEqual({
      question: 'intent',
      distribution: [
        { option: 'bug-fix', probability: 0.8 },
        { option: 'other', probability: 0.2 },
      ],
    });
    expect(outcome.result.answers['effort']).toEqual({
      question: 'effort',
      distribution: [
        { option: '0', probability: 0.1 },
        { option: '1', probability: 0.9 },
      ],
    });
  });

  it('disables SDK retries: one HTTP attempt on failure', async () => {
    const calls: RecordedCall[] = [];
    const adapter = createJevAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeTransport(calls, () => new Response('busy', { status: 500 })),
    });
    const outcome = await adapter.judge('state', continuityInput(), TOKENS, OPTS);
    expect(outcome.ok).toBe(false);
    if (outcome.ok) return;
    expect(outcome.error.code).toBe('CLASSIFIER_UNAVAILABLE');
    expect(calls).toHaveLength(1);
  });

  it('cancels in-flight calls without leaking state text', async () => {
    const calls: RecordedCall[] = [];
    const adapter = createJevAdapter({ apiKey: FAKE_KEY, fetchImpl: hangingFetch(calls) });
    const controller = new AbortController();
    const pending = adapter.judge('secret-state-body', continuityInput(), TOKENS, {
      signal: controller.signal,
      deadlineAtMs: 60000,
      now: () => 0,
    });
    controller.abort();
    const outcome = await pending;
    expect(outcome.ok).toBe(false);
    if (outcome.ok) return;
    expect(outcome.error.code).toBe('CANCELLED');
    expect(JSON.stringify(outcome.error)).not.toContain('secret-state-body');
    expect(calls.length).toBeLessThanOrEqual(1);
  });

  it('bounds the SDK timeout by the remaining deadline', async () => {
    const calls: RecordedCall[] = [];
    const adapter = createJevAdapter({ apiKey: FAKE_KEY, fetchImpl: hangingFetch(calls) });
    const started = Date.now();
    const outcome = await adapter.judge('state', continuityInput(), TOKENS, {
      signal: new AbortController().signal,
      deadlineAtMs: 40,
      now: () => 0,
    });
    const elapsed = Date.now() - started;
    expect(outcome.ok).toBe(false);
    if (outcome.ok) return;
    expect(outcome.error.code).toBe('DEADLINE_EXCEEDED');
    expect(elapsed).toBeLessThan(10000);
    expect(calls).toHaveLength(1);
  });

  it('enforces text-only input and context bounds before dispatch', async () => {
    const calls: RecordedCall[] = [];
    const adapter = createJevAdapter({
      apiKey: FAKE_KEY,
      fetchImpl: fakeTransport(calls, () => okResponse(okPayload())),
    });
    const oversized = await adapter.judge(
      'state',
      continuityInput(),
      { stateTokens: 60000, longestQuestionTokens: 100, totalTokens: 60100 },
      OPTS,
    );
    expect(oversized.ok).toBe(false);
    const binary = await adapter.judge(
      { bytes: [1, 2, 3] } as unknown as string,
      continuityInput(),
      TOKENS,
      OPTS,
    );
    expect(binary.ok).toBe(false);
    const emptyQuestions = await adapter.judge('state', [], TOKENS, OPTS);
    expect(emptyQuestions.ok).toBe(false);
    expect(calls).toHaveLength(0);
  });

  it('rejects malformed answers without leaking content', async () => {
    const cases: unknown[] = [
      {
        model: 'jev-1.13.0',
        answers: { continuity: { type: 'noul', noul: 7 } },
        usage: { input_tokens: 1, output_tokens: 0 },
      },
      {
        model: 'jev-1.13.0',
        answers: {
          continuity: { type: 'choice', choice: 'x', confidence: 1, probabilities: { x: 1 } },
        },
        usage: { input_tokens: 1, output_tokens: 0 },
      },
      {
        model: '',
        answers: { continuity: { type: 'noul', noul: 0.5 } },
        usage: { input_tokens: 1, output_tokens: 0 },
      },
      { model: 'jev-1.13.0', answers: {}, usage: { input_tokens: 1, output_tokens: 0 } },
    ];
    for (const payload of cases) {
      const calls: RecordedCall[] = [];
      const adapter = createJevAdapter({
        apiKey: FAKE_KEY,
        fetchImpl: fakeTransport(calls, () => okResponse(payload)),
      });
      const outcome = await adapter.judge('classified-state-text', continuityInput(), TOKENS, OPTS);
      expect(outcome.ok).toBe(false);
      if (outcome.ok) continue;
      expect(outcome.error.code).toBe('CLASSIFIER_UNAVAILABLE');
      expect(JSON.stringify(outcome.error)).not.toContain('classified-state-text');
    }
  });
});
