// T030 acceptance: pre-content fallback, no post-content splice, raw tool
// fragments, single terminal events, late usage, uncertain dispatch, abort,
// and one deadline/budget across every retry layer, in both recovery modes.
import { describe, expect, it } from 'vitest';
import type {
  ActualModel,
  CandidateId,
  CapabilityResolution,
  Money,
  PolicyRule,
  StreamEvent,
} from '@heimdall/contracts';
import {
  invokeRoute,
  type CompletionProvider,
  type CompletionRequest,
  type CoordinatorInputs,
  type RankedAttempt,
} from '../src/modules/invocation/public.js';
import {
  createFakeClock,
  runFakeScenario,
  type FakeInvokeRequest,
  type FakeScenario,
} from '@heimdall/testkit';

const USD = (amount: string): Money => ({ currency: 'USD', amount });
const ATTEMPT = 'att_coord00001';

function policy(): PolicyRule {
  return {
    allowlist: [],
    quality: { reference: 'test-baseline', maxRegression: '0.05' },
    latency: { maxP99Ms: 30000 },
    reliability: { minSuccessRate: '0.99' },
    riskMinimum: 'standard',
    egress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    classifierEgress: { regions: ['synthetic-region-1'], providers: ['synthetic-hosted-alpha'] },
    budgets: { hardCap: { currency: 'USD', amount: '100.00' } },
  };
}

function capability(): CapabilityResolution {
  return {
    candidate: 'cand_aaaa0001',
    revision: 'rev_test000001',
    modalities: {
      text: 'verified',
      image: 'unknown',
      audio: 'unknown',
      video: 'unknown',
      file: 'unknown',
      mixed: 'unknown',
    },
    tools: { genericToolCalling: 'verified', structuredOutput: 'verified' },
    capacity: { safeInputTokens: 96000, safeOutputTokens: 16000, outputReserveTokens: 4000 },
    policyVersion: 'pol_test000001',
  };
}

function ranked(ids: string[]): RankedAttempt[] {
  return ids.map((id) => ({
    candidateId: id as CandidateId,
    capability: { ...capability(), candidate: id as CandidateId },
    model: `model-for-${id}`,
  }));
}

function textFinish(text: string): StreamEvent[] {
  return [
    { attempt: ATTEMPT, seq: 0, kind: 'text', delta: text },
    { attempt: ATTEMPT, seq: 1, kind: 'finish', reason: 'completed' },
  ];
}

/** Scripted port adapter over the T017 fake: per-call scenarios in order. */
function scriptedProvider(
  scenarios: FakeScenario[],
  calls: string[],
  reportModel?: ActualModel,
  seenRequests: CompletionRequest[] = [],
): CompletionProvider {
  let index = 0;
  return {
    id: 'test-scripted',
    invoke: async (request, opts) => {
      calls.push(request.candidateId);
      seenRequests.push(request);
      const scenario = scenarios[Math.min(index, scenarios.length - 1)];
      index += 1;
      const fakeRequest: FakeInvokeRequest = {
        attemptId: ATTEMPT,
        candidateId: request.candidateId,
        toolIds: [],
        request: {
          applicationProfile: 'chat',
          policyRef: 'pol_test000001',
          messages: request.messages,
        },
      };
      const clock = createFakeClock();
      const run = runFakeScenario(scenario ?? { name: 'empty', steps: [] }, fakeRequest, clock);
      async function* events(): AsyncGenerator<StreamEvent> {
        for (const event of run.events) {
          if (opts.signal.aborted) return;
          yield event;
        }
      }
      return { actual: reportModel ?? run.actualModel, events: events() };
    },
  };
}

function baseInputs(
  ids: string[],
  providers: Partial<Record<string, CompletionProvider>>,
): CoordinatorInputs {
  return {
    ranked: ranked(ids),
    policy: policy(),
    tools: [],
    messages: [{ role: 'user', content: [{ type: 'text', text: 'hi' }] }],
    tokenNeeds: { inputTokens: 100, toolSchemaTokens: 0, requiredOutputTokens: 100 },
    ledger: {
      hardCap: USD('10.00'),
      reservedActive: USD('0'),
      confirmedTotal: USD('0'),
      uncertainTotal: USD('0'),
    },
    attemptCostBound: () => USD('1.00'),
    providers,
    maxAttempts: 5,
    maxSameModelRetries: 1,
    mode: 'internal',
    deadlineAtMs: 60000,
    now: () => 0,
    signal: new AbortController().signal,
    attemptId: ATTEMPT,
  };
}

describe('invocation coordinator', () => {
  it('completes first try with exact event order', async () => {
    const calls: string[] = [];
    const providers = {
      cand_aaaa0001: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('hello') }] }],
        calls,
      ),
    };
    const result = await invokeRoute(baseInputs(['cand_aaaa0001'], providers));
    expect(result.status).toBe('completed');
    if (result.status !== 'completed') return;
    expect(result.events.map((e) => e.kind)).toEqual(['text', 'finish']);
    expect(result.attemptsUsed).toBe(1);
    expect(calls).toEqual(['cand_aaaa0001']);
  });

  it('retries the same model on retryable pre-commit failure, then succeeds', async () => {
    const calls: string[] = [];
    const fail = {
      name: 'fail',
      steps: [
        {
          kind: 'fail',
          error: {
            code: 'PROVIDER_UNAVAILABLE',
            message: 'down',
            retryable: true,
            certainty: 'not_started',
          },
        },
      ],
    } satisfies FakeScenario;
    const providers = {
      cand_aaaa0001: scriptedProvider(
        [fail, { name: 'ok', steps: [{ kind: 'events', events: textFinish('recovered') }] }],
        calls,
      ),
    };
    const result = await invokeRoute(baseInputs(['cand_aaaa0001'], providers));
    expect(result.status).toBe('completed');
    if (result.status !== 'completed') return;
    expect(result.attemptsUsed).toBe(2);
    expect(calls).toEqual(['cand_aaaa0001', 'cand_aaaa0001']);
    const terminals = result.events.filter((e) => e.kind === 'finish' || e.kind === 'error');
    expect(terminals).toHaveLength(1);
  });

  it('falls back to the next ranked model after retry exhaustion', async () => {
    const calls: string[] = [];
    const fail = {
      name: 'fail',
      steps: [
        {
          kind: 'fail',
          error: {
            code: 'PROVIDER_UNAVAILABLE',
            message: 'down',
            retryable: true,
            certainty: 'not_started',
          },
        },
      ],
    } satisfies FakeScenario;
    const providers = {
      cand_aaaa0001: scriptedProvider([fail, fail], calls),
      cand_bbbb0002: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('fallback') }] }],
        calls,
      ),
    };
    const result = await invokeRoute({
      ...baseInputs(['cand_aaaa0001', 'cand_bbbb0002'], providers),
      maxSameModelRetries: 1,
    });
    expect(result.status).toBe('completed');
    if (result.status !== 'completed') return;
    expect(result.candidateId).toBe('cand_bbbb0002');
    expect(calls).toEqual(['cand_aaaa0001', 'cand_aaaa0001', 'cand_bbbb0002']);
  });

  it('skips retry on non-retryable errors and falls back at once', async () => {
    const calls: string[] = [];
    const denied = {
      name: 'denied',
      steps: [
        {
          kind: 'fail',
          error: {
            code: 'POLICY_DENIED',
            message: 'no',
            retryable: false,
            certainty: 'not_started',
          },
        },
      ],
    } satisfies FakeScenario;
    const providers = {
      cand_aaaa0001: scriptedProvider([denied], calls),
      cand_bbbb0002: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('next') }] }],
        calls,
      ),
    };
    const result = await invokeRoute(baseInputs(['cand_aaaa0001', 'cand_bbbb0002'], providers));
    expect(result.status).toBe('completed');
    if (result.status !== 'completed') return;
    expect(calls).toEqual(['cand_aaaa0001', 'cand_bbbb0002']);
  });

  it('never splices a new model after visible content', async () => {
    const calls: string[] = [];
    const providers = {
      cand_aaaa0001: scriptedProvider(
        [
          {
            name: 'cut',
            steps: [
              {
                kind: 'events',
                events: [{ attempt: ATTEMPT, seq: 0, kind: 'text', delta: 'prefix' }],
              },
              { kind: 'disconnect' },
            ],
          },
        ],
        calls,
      ),
      cand_bbbb0002: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('other') }] }],
        calls,
      ),
    };
    const result = await invokeRoute(baseInputs(['cand_aaaa0001', 'cand_bbbb0002'], providers));
    expect(result.status).toBe('interrupted');
    if (result.status !== 'interrupted') return;
    expect(
      result.events.map((e) => (e.kind === 'text' ? (e as { delta: string }).delta : e.kind)),
    ).toEqual(['prefix']);
    expect(calls).toEqual(['cand_aaaa0001']);
  });

  it('passes raw tool fragments through byte-identical', async () => {
    const calls: string[] = [];
    const fragments: StreamEvent[] = [
      { attempt: ATTEMPT, seq: 0, kind: 'tool_call', callId: 'c1', argumentsFragment: '{"a":' },
      { attempt: ATTEMPT, seq: 1, kind: 'tool_call', callId: 'c1', argumentsFragment: '1}' },
      { attempt: ATTEMPT, seq: 2, kind: 'finish', reason: 'completed' },
    ];
    const providers = {
      cand_aaaa0001: scriptedProvider(
        [{ name: 'frag', steps: [{ kind: 'events', events: fragments }] }],
        calls,
      ),
    };
    const result = await invokeRoute(baseInputs(['cand_aaaa0001'], providers));
    expect(result.status).toBe('completed');
    if (result.status !== 'completed') return;
    expect(result.events).toEqual(fragments);
  });

  it('reconciles late usage without fabricating values', async () => {
    const calls: string[] = [];
    const events: StreamEvent[] = [
      { attempt: ATTEMPT, seq: 0, kind: 'text', delta: 'hi' },
      { attempt: ATTEMPT, seq: 1, kind: 'finish', reason: 'completed' },
      { attempt: ATTEMPT, seq: 2, kind: 'usage', usage: { inputTokens: 10, outputTokens: 5 } },
    ];
    const providers = {
      cand_aaaa0001: scriptedProvider(
        [{ name: 'late', steps: [{ kind: 'events', events }] }],
        calls,
      ),
    };
    const result = await invokeRoute({
      ...baseInputs(['cand_aaaa0001'], providers),
      priceUsage: (usage) =>
        usage.inputTokens === 10 && usage.outputTokens === 5 ? USD('0.01') : undefined,
    });
    expect(result.status).toBe('completed');
    if (result.status !== 'completed') return;
    expect(result.usage).toEqual({ inputTokens: 10, outputTokens: 5 });
    expect(result.ledger.confirmedTotal).toEqual(USD('0.01'));
  });

  it('cancels mid-stream with the prefix preserved and spend uncertain', async () => {
    const calls: string[] = [];
    const controller = new AbortController();
    let releaseSecond!: () => void;
    const gate = new Promise<void>((resolve) => {
      releaseSecond = resolve;
    });
    const provider: CompletionProvider = {
      id: 'gated',
      invoke: async (request) => {
        calls.push(request.candidateId);
        async function* events(): AsyncGenerator<StreamEvent> {
          yield { attempt: ATTEMPT, seq: 0, kind: 'text', delta: 'part' };
          // Abort at a precise point: after the first delta is consumed, the
          // coordinator's next read observes the abort instead of more events.
          controller.abort();
          await gate;
          return;
        }
        return {
          actual: { provider: 'testkit-fake', model: request.candidateId },
          events: events(),
        };
      },
    };
    const pending = invokeRoute({
      ...baseInputs(['cand_aaaa0001'], { cand_aaaa0001: provider }),
      signal: controller.signal,
    });
    await Promise.resolve();
    releaseSecond();
    const result = await pending;
    expect(result.status).toBe('interrupted');
    if (result.status !== 'interrupted') return;
    expect(result.reason).toBe('cancelled');
    expect(result.events).toHaveLength(1);
    expect(result.ledger.uncertainTotal).toEqual(USD('1'));
  });

  it('refuses dispatch past the deadline or the budget', async () => {
    const calls: string[] = [];
    const providers = {
      cand_aaaa0001: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('x') }] }],
        calls,
      ),
    };
    const late = await invokeRoute({
      ...baseInputs(['cand_aaaa0001'], providers),
      deadlineAtMs: 0,
      now: () => 1000,
    });
    expect(late.status).toBe('failed');
    if (late.status !== 'failed') return;
    expect(late.error.code).toBe('DEADLINE_EXCEEDED');

    const broke = await invokeRoute({
      ...baseInputs(['cand_aaaa0001'], providers),
      ledger: {
        hardCap: USD('0.50'),
        reservedActive: USD('0'),
        confirmedTotal: USD('0'),
        uncertainTotal: USD('0'),
      },
    });
    expect(broke.status).toBe('failed');
    if (broke.status !== 'failed') return;
    expect(broke.error.code).toBe('BUDGET_EXCEEDED');
    expect(calls).toEqual([]);
  });

  it('holds one deadline and attempt bound across every retry layer', async () => {
    const calls: string[] = [];
    const fail = {
      name: 'fail',
      steps: [
        {
          kind: 'fail',
          error: {
            code: 'PROVIDER_UNAVAILABLE',
            message: 'down',
            retryable: true,
            certainty: 'not_started',
          },
        },
      ],
    } satisfies FakeScenario;
    const providers = {
      cand_aaaa0001: scriptedProvider([fail, fail, fail, fail], calls),
      cand_bbbb0002: scriptedProvider([fail, fail], calls),
    };
    const result = await invokeRoute({
      ...baseInputs(['cand_aaaa0001', 'cand_bbbb0002'], providers),
      maxAttempts: 3,
      maxSameModelRetries: 5,
    });
    expect(result.status).toBe('failed');
    if (result.status !== 'failed') return;
    expect(result.attemptsUsed).toBe(3);
    expect(calls).toHaveLength(3);
  });

  it('returns recovery actions instead of dispatching in caller mode', async () => {
    const calls: string[] = [];
    const fail = {
      name: 'fail',
      steps: [
        {
          kind: 'fail',
          error: {
            code: 'PROVIDER_UNAVAILABLE',
            message: 'down',
            retryable: true,
            certainty: 'not_started',
          },
        },
      ],
    } satisfies FakeScenario;
    const providers = {
      cand_aaaa0001: scriptedProvider([fail], calls),
      cand_bbbb0002: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('next') }] }],
        calls,
      ),
    };
    const result = await invokeRoute({
      ...baseInputs(['cand_aaaa0001', 'cand_bbbb0002'], providers),
      mode: 'caller_coordinated',
      maxSameModelRetries: 0,
    });
    expect(result.status).toBe('recover');
    if (result.status !== 'recover') return;
    expect(result.action).toMatchObject({ kind: 'fallback_next', candidateId: 'cand_bbbb0002' });
    expect(calls).toEqual(['cand_aaaa0001']);
  });

  it('never dispatches past a strict pin', async () => {
    const calls: string[] = [];
    const providers = {
      cand_aaaa0001: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('pinned') }] }],
        calls,
      ),
      cand_bbbb0002: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('other') }] }],
        calls,
      ),
    };
    const result = await invokeRoute({
      ...baseInputs(['cand_aaaa0001', 'cand_bbbb0002'], providers),
      pin: { candidate: 'cand_aaaa0001', allowFallback: false },
    });
    expect(result.status).toBe('completed');
    if (result.status !== 'completed') return;
    expect(result.candidateId).toBe('cand_aaaa0001');
    expect(calls).toEqual(['cand_aaaa0001']);
  });

  it('falls back to an affordable model when the primary exceeds budget', async () => {
    const calls: string[] = [];
    const providers = {
      cand_aaaa0001: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('expensive') }] }],
        calls,
      ),
      cand_bbbb0002: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('cheap') }] }],
        calls,
      ),
    };
    const bounds: Record<string, Money> = {
      cand_aaaa0001: USD('11.00'),
      cand_bbbb0002: USD('1.00'),
    };
    const result = await invokeRoute({
      ...baseInputs(['cand_aaaa0001', 'cand_bbbb0002'], providers),
      attemptCostBound: (id) => bounds[id],
      ledger: {
        hardCap: USD('10.00'),
        reservedActive: USD('0'),
        confirmedTotal: USD('0'),
        uncertainTotal: USD('0'),
      },
    });
    expect(result.status).toBe('completed');
    if (result.status !== 'completed') return;
    expect(result.candidateId).toBe('cand_bbbb0002');
    expect(calls).toEqual(['cand_bbbb0002']);
  });

  it('refuses dispatch on a pre-aborted signal without spending', async () => {
    const calls: string[] = [];
    const providers = {
      cand_aaaa0001: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('x') }] }],
        calls,
      ),
    };
    const controller = new AbortController();
    controller.abort();
    const result = await invokeRoute({
      ...baseInputs(['cand_aaaa0001'], providers),
      signal: controller.signal,
    });
    expect(result.status).toBe('interrupted');
    if (result.status !== 'interrupted') return;
    expect(result.reason).toBe('cancelled');
    expect(result.events).toEqual([]);
    expect(calls).toEqual([]);
    expect(result.ledger).toMatchObject({
      reservedActive: USD('0'),
      confirmedTotal: USD('0'),
      uncertainTotal: USD('0'),
    });
  });

  it('interrupts committed errors with the prefix instead of retrying', async () => {
    for (const retryable of [true, false]) {
      const calls: string[] = [];
      const providers = {
        cand_aaaa0001: scriptedProvider(
          [
            {
              name: 'late-error',
              steps: [
                {
                  kind: 'events',
                  events: [
                    { attempt: ATTEMPT, seq: 0, kind: 'text', delta: 'prefix' },
                    {
                      attempt: ATTEMPT,
                      seq: 1,
                      kind: 'error',
                      error: {
                        code: 'PROVIDER_UNAVAILABLE',
                        message: 'late',
                        retryable,
                        certainty: 'started',
                      },
                    },
                  ],
                },
              ],
            },
          ],
          calls,
        ),
        cand_bbbb0002: scriptedProvider(
          [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('other') }] }],
          calls,
        ),
      };
      const result = await invokeRoute(baseInputs(['cand_aaaa0001', 'cand_bbbb0002'], providers));
      expect(result.status).toBe('interrupted');
      if (result.status !== 'interrupted') return;
      // The delivered prefix keeps both the text and the terminal error event.
      expect(
        result.events.map((e) => (e.kind === 'text' ? (e as { delta: string }).delta : e.kind)),
      ).toEqual(['prefix', 'error']);
      expect(calls).toEqual(['cand_aaaa0001']);
    }
  });

  it('rejects invalid terminal sequences without splicing', async () => {
    const calls: string[] = [];
    const providers = {
      cand_aaaa0001: scriptedProvider(
        [
          {
            name: 'double-finish',
            steps: [
              {
                kind: 'events',
                events: [
                  { attempt: ATTEMPT, seq: 0, kind: 'finish', reason: 'completed' },
                  { attempt: ATTEMPT, seq: 1, kind: 'finish', reason: 'completed' },
                ],
              },
            ],
          },
        ],
        calls,
      ),
    };
    const doubleFinish = await invokeRoute(baseInputs(['cand_aaaa0001'], providers));
    expect(doubleFinish.status).toBe('failed');
    if (doubleFinish.status !== 'failed') return;
    expect(doubleFinish.error.code).toBe('PROVIDER_PROTOCOL_ERROR');
  });

  it('survives iterator exceptions with commitment intact', async () => {
    const calls: string[] = [];
    const exploding: CompletionProvider = {
      id: 'exploding',
      invoke: async (request) => {
        calls.push(request.candidateId);
        async function* events(): AsyncGenerator<StreamEvent> {
          yield { attempt: ATTEMPT, seq: 0, kind: 'text', delta: 'part' };
          throw new Error('socket reset');
        }
        return {
          actual: { provider: 'testkit-fake', model: request.candidateId },
          events: events(),
        };
      },
    };
    const result = await invokeRoute(baseInputs(['cand_aaaa0001'], { cand_aaaa0001: exploding }));
    expect(result.status).toBe('interrupted');
    if (result.status !== 'interrupted') return;
    expect(result.events).toHaveLength(1);
    expect(result.ledger.uncertainTotal).toEqual(USD('1'));
  });

  it('forwards output bounds and schema to the provider', async () => {
    const calls: string[] = [];
    const seen: CompletionRequest[] = [];
    const providers = {
      cand_aaaa0001: scriptedProvider(
        [{ name: 'ok', steps: [{ kind: 'events', events: textFinish('x') }] }],
        calls,
        undefined,
        seen,
      ),
    };
    const schema = { type: 'object', properties: { answer: { type: 'string' } } };
    const result = await invokeRoute({
      ...baseInputs(['cand_aaaa0001'], providers),
      outputSchema: schema,
    });
    expect(result.status).toBe('completed');
    // requiredOutput 100 + alpha output reserve 4000.
    expect(seen[0]?.maxOutputTokens).toBe(4100);
    expect(seen[0]?.outputSchema).toEqual(schema);
  });

  it('bounds stalled dispatches with the invoke timeout', async () => {
    const calls: string[] = [];
    const stalled: CompletionProvider = {
      id: 'stalled',
      invoke: async (request) => {
        calls.push(request.candidateId);
        async function* events(): AsyncGenerator<StreamEvent> {
          await new Promise(() => {});
          yield { attempt: ATTEMPT, seq: 0, kind: 'text', delta: 'never' };
        }
        return {
          actual: { provider: 'testkit-fake', model: request.candidateId },
          events: events(),
        };
      },
    };
    const started = Date.now();
    const result = await invokeRoute({
      ...baseInputs(['cand_aaaa0001'], { cand_aaaa0001: stalled }),
      invokeTimeoutMs: 50,
      maxAttempts: 1,
      maxSameModelRetries: 0,
      deadlineAtMs: 600000,
      now: () => 0,
    });
    const elapsed = Date.now() - started;
    expect(['failed', 'interrupted']).toContain(result.status);
    expect(elapsed).toBeLessThan(5000);
    expect(calls).toEqual(['cand_aaaa0001']);
  });
});
