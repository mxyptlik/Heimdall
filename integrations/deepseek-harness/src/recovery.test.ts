// T039 recovery tests. Caller-coordinated fallback through agent/request-error
// with one shared attempt sequence. Keyless: fake gateway behind SDK fetch,
// fake DSH host with waterfall semantics.
//
// Turn numbering follows the upstream loop: a retry opens a NEW numbered turn
// ("retry is not another step inside the failed turn"), so consecutive
// failures arrive with incrementing turns while duplicate delivery repeats the
// same turn/step pair.

import { describe, expect, it } from 'vitest';
import type { RouteResult, StreamEvent } from '@heimdall/contracts';
import { HeimdallClient } from '@heimdall/sdk';
import { HeimdallAdapter, type PreparedDecision } from './heimdall-adapter.js';
import {
  RoutingStateStore,
  installHeimdallRouting,
  type PendingInput,
  type RoutingAgent,
} from './routing.js';
import { RecoveryTracker, handleRequestError } from './recovery.js';
import type { DshHostContext, DshLlmAdapter, DshStreamChunk } from './dsh-types.js';

const PRIMARY = 'cand_test00000001';
const FALLBACK = 'cand_test00000002';

function routeResultFixture(candidate: string, fallbacks: string[]): RouteResult {
  return {
    decisionId: 'dec_test00000001',
    candidateId: candidate,
    candidateRevision: 'rev_test00000001',
    selectedToolIds: ['search'],
    rankedFallbacks: fallbacks,
    reasonCodes: ['model_selected'],
    dependencyVersions: { policy: 'pol_test000001', catalog: 'rev_test000001' },
    routingState: {
      stateVersion: 'v1',
      priorCandidate: candidate,
      objective: 'fix the login bug',
      parentRevision: 'pr_0000000000000001',
    },
    retention: { retained: false, reason: 'fresh_selection' },
  };
}

interface RecordedCall {
  url: string;
  init: RequestInit;
  body: unknown;
}

function sseBody(events: StreamEvent[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  const frames = events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('') + 'data: [DONE]\n\n';
  return new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(frames));
      controller.close();
    },
  });
}

function textEvents(text: string): StreamEvent[] {
  return [
    { attempt: 'att_test000001', seq: 0, kind: 'text', delta: text },
    { attempt: 'att_test000001', seq: 1, kind: 'finish', reason: 'completed' },
  ] as StreamEvent[];
}

/** Fake gateway: routes name the primary with one fallback; invokes stream text. */
function fakeGateway(calls: RecordedCall[]): typeof globalThis.fetch {
  return (async (url: string, init?: RequestInit) => {
    let body: unknown = undefined;
    try {
      body = init?.body ? JSON.parse(init.body as string) : undefined;
    } catch {
      body = undefined;
    }
    calls.push({ url, init: init ?? {}, body });
    if (url.endsWith('/v1/routes')) {
      return new Response(JSON.stringify(routeResultFixture(PRIMARY, [FALLBACK])), { status: 200 });
    }
    if (url.endsWith('/v1/models')) {
      return new Response(JSON.stringify({ tenant: 't', revision: 'r', records: [] }), { status: 200 });
    }
    if (url.endsWith('/v1/invocations')) {
      return new Response(sseBody(textEvents('ok')), {
        status: 200,
        headers: { 'content-type': 'text/event-stream' },
      });
    }
    return new Response('not found', { status: 404 });
  }) as typeof globalThis.fetch;
}

class FakeHost implements DshHostContext {
  readonly handlers = new Map<string, ((...args: any[]) => unknown)[]>();
  readonly llm = {
    registerAdapter: (_providers: string[], _adapter: DshLlmAdapter): (() => void) => () => {},
  };

  on(event: string, handler: (...args: any[]) => unknown): () => void {
    const list = this.handlers.get(event) ?? [];
    list.push(handler);
    this.handlers.set(event, list);
    return () => {
      this.handlers.set(
        event,
        (this.handlers.get(event) ?? []).filter((fn) => fn !== handler),
      );
    };
  }

  handler(event: string, index = 0): (...args: any[]) => unknown {
    const handler = (this.handlers.get(event) ?? [])[index];
    if (!handler) throw new Error(`no handler for ${event}`);
    return handler;
  }
}

function testAgent(id = 'agent-1'): RoutingAgent {
  return { id, options: {} };
}

function pendingFixture(): PendingInput {
  return {
    messages: [{ role: 'user', content: [{ type: 'text', text: 'fix the login bug' }] }],
    tools: [{ name: 'search', description: 'Search code', parameters: { type: 'object' } }],
    toolMode: 'native',
  };
}

function wiring(calls: RecordedCall[]) {
  const client = new HeimdallClient({
    baseUrl: 'http://heimdall.test',
    apiKey: 'test-key',
    fetch: fakeGateway(calls),
  });
  const store = new RoutingStateStore();
  const decisions = new Map<string, PreparedDecision>();
  const tracker = new RecoveryTracker();
  const agent = testAgent();
  const deps = {
    client,
    applicationProfile: 'coding-agent' as const,
    policyRef: 'pol_test000001',
    providerRoute: 'heimdall',
    getPending: () => pendingFixture(),
    getSessionKey: () => 'sess-1',
    store,
    decisions,
    recovery: tracker,
  };
  return { client, store, decisions, tracker, agent, deps };
}

function assembleInput() {
  return { variables: {}, sections: [], contexts: [], tools: pendingFixture().tools };
}

async function prepare(host: FakeHost): Promise<void> {
  const assembly = assembleInput();
  await host.handler('system-prompt/assemble')(assembly, {}, async () => assembly);
}

function errorPayload(overrides: Partial<{ turn: number; step: number; code: string; aborted: boolean }> = {}) {
  const controller = new AbortController();
  if (overrides.aborted === true) controller.abort();
  return {
    failure: { code: overrides.code ?? 'PROVIDER_UNAVAILABLE', message: 'down' },
    turn: overrides.turn ?? 1,
    step: overrides.step ?? 1,
    provider: 'heimdall',
    signal: controller.signal,
  };
}

type ErrorHandler = (
  payload: ReturnType<typeof errorPayload>,
  next: () => Promise<{ kind: 'retry' } | undefined>,
) => Promise<{ kind: 'retry' } | undefined>;

function requestError(host: FakeHost): ErrorHandler {
  return host.handler('agent/request-error') as ErrorHandler;
}

describe('caller-coordinated fallback', () => {
  it('advances one logged next-eligible attempt on pre-content failure', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent } = wiring(calls);    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, agent, deps);
    await prepare(host);
    expect(deps.decisions.get('sess-1')?.candidateId).toBe(PRIMARY);

    let delegated = false;
    const action = await requestError(host)(errorPayload(), async () => {
      delegated = true;
      return undefined;
    });

    // Owned recovery: retry without delegating, so llm-retry cannot duplicate it.
    expect(action).toEqual({ kind: 'retry' });
    expect(delegated).toBe(false);
    expect(deps.decisions.get('sess-1')?.candidateId).toBe(FALLBACK);
    // Continuity follows the serving candidate, or retention would flap back
    // to the failed primary on the next turn.
    expect(deps.decisions.get('sess-1')?.routingState.priorCandidate).toBe(FALLBACK);
    expect(deps.store.load('sess-1')?.state.priorCandidate).toBe(FALLBACK);

    // The retry turn routes the fallback candidate: each actual candidate is
    // logged before its invocation.
    const config = (await host.handler('agent/request')(
      { agent, turn: 2, step: 1 },
      async () => ({ provider: 'heimdall', model: PRIMARY }),
    )) as { provider: string; model: string };
    expect(config).toMatchObject({ provider: 'heimdall', model: FALLBACK });
    // No new gateway route call: the fallback came from the prepared ranking.
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(1);
    dispose();
  });

  it('delegates when fallbacks are exhausted instead of inventing candidates', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, agent, deps);
    await prepare(host);

    let delegated = 0;
    const delegate = async () => {
      delegated += 1;
      return undefined;
    };
    // Turn 1 fails on the primary: advance to the ranked fallback.
    expect(await requestError(host)(errorPayload({ turn: 1, step: 1 }), delegate)).toEqual({
      kind: 'retry',
    });
    // The retry turn fails on the fallback: nothing left ranked, so delegate
    // to the next owner instead of inventing a candidate.
    expect(await requestError(host)(errorPayload({ turn: 2, step: 1 }), delegate)).toBeUndefined();
    expect(delegated).toBe(1);
    expect(deps.decisions.get('sess-1')?.candidateId).toBe(FALLBACK);
    dispose();
  });

  it('never restarts the answer transparently after content commits', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent, tracker } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, agent, deps);
    await prepare(host);

    // The adapter signalled committed content for this session.
    tracker.noteCommitted('sess-1');
    let delegated = false;
    const action = await requestError(host)(errorPayload(), async () => {
      delegated = true;
      return undefined;
    });
    expect(action).toBeUndefined();
    expect(delegated).toBe(true);
    // No advance: the same candidate stands, the prefix stays logged.
    expect(deps.decisions.get('sess-1')?.candidateId).toBe(PRIMARY);
    expect(tracker.attemptLog('sess-1')).toHaveLength(1);
    expect(tracker.attemptLog('sess-1')[0]).toMatchObject({ candidateId: PRIMARY, outcome: 'interrupted' });
    dispose();
  });

  it('a committed turn that succeeds does not poison the next turn', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent, tracker } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, agent, deps);
    await prepare(host);

    // Turn 1 committed content and succeeded (no request-error offered, so the
    // flag is still set). Turn 2 opens with a fresh request, which clears it.
    tracker.noteCommitted('sess-1');
    await host.handler('agent/request')({ agent, turn: 2, step: 1 }, async () => ({ provider: 'x', model: 'y' }));

    // Turn 2 then fails before any content: still eligible for fallback.
    const action = await requestError(host)(errorPayload({ turn: 2, step: 1 }), async () => undefined);
    expect(action).toEqual({ kind: 'retry' });
    expect(deps.decisions.get('sess-1')?.candidateId).toBe(FALLBACK);
    dispose();
  });

  it('propagates cancellation faithfully without retrying', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent, tracker } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, agent, deps);
    await prepare(host);

    for (const payload of [
      errorPayload({ aborted: true }),
      errorPayload({ code: 'ABORTED' }),
      errorPayload({ code: 'CANCELLED' }),
    ]) {
      let delegated = false;
      const action = await requestError(host)(payload, async () => {
        delegated = true;
        return undefined;
      });
      expect(action).toBeUndefined();
      expect(delegated).toBe(true);
    }
    expect(deps.decisions.get('sess-1')?.candidateId).toBe(PRIMARY);
    expect(tracker.attemptLog('sess-1')).toHaveLength(0);
    dispose();
  });

  it('treats timeouts as retryable transients, not cancellations', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, agent, deps);
    await prepare(host);

    const action = await requestError(host)(errorPayload({ code: 'TIMEOUT' }), async () => undefined);
    expect(action).toEqual({ kind: 'retry' });
    expect(deps.decisions.get('sess-1')?.candidateId).toBe(FALLBACK);
    dispose();
  });

  it('leaves overflow and offload failures to their owning listeners', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent, tracker } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, agent, deps);
    await prepare(host);

    for (const code of ['CONTEXT_WINDOW_EXCEEDED', 'IMAGE_OFFLOAD_REQUIRED']) {
      let delegated = false;
      const action = await requestError(host)(errorPayload({ code }), async () => {
        delegated = true;
        return undefined;
      });
      expect(action).toBeUndefined();
      expect(delegated).toBe(true);
    }
    // Untouched: same candidate, no attempt recorded, fallback budget intact.
    expect(deps.decisions.get('sess-1')?.candidateId).toBe(PRIMARY);
    expect(tracker.attemptLog('sess-1')).toHaveLength(0);
    expect(await requestError(host)(errorPayload({ code: 'PROVIDER_UNAVAILABLE' }), async () => undefined)).toEqual({
      kind: 'retry',
    });
    dispose();
  });

  it('ignores duplicate delivery of the same failed step', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent, tracker } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, agent, deps);
    await prepare(host);

    let delegated = 0;
    const delegate = async () => {
      delegated += 1;
      return undefined;
    };
    expect(await requestError(host)(errorPayload({ turn: 1, step: 1 }), delegate)).toEqual({
      kind: 'retry',
    });
    // Same turn/step delivered again (duplicated stream recovery): no second advance.
    expect(await requestError(host)(errorPayload({ turn: 1, step: 1 }), delegate)).toBeUndefined();
    expect(delegated).toBe(1);
    expect(tracker.attemptLog('sess-1')).toHaveLength(1);
    dispose();
  });

  it('totals every attempt in one shared sequence', async () => {
    const tracker = new RecoveryTracker();
    const decisions = new Map<string, PreparedDecision>([
      [
        'sess-1',
        {
          candidateId: PRIMARY,
          decisionId: 'dec_test00000001',
          routingState: routeResultFixture(PRIMARY, [FALLBACK]).routingState,
          selectedToolIds: ['search'],
          fallbacks: [FALLBACK],
        },
      ],
    ]);
    const deps = {
      getSessionKey: () => 'sess-1',
      currentDecision: (key: string) => decisions.get(key),
      advanceDecision: (key: string, candidateId: string) => {
        const current = decisions.get(key);
        if (current) decisions.set(key, { ...current, candidateId });
      },
      tracker,
    };
    const delegate = async () => undefined;
    // Consecutive failures arrive on new retry turns with distinct turn numbers.
    await handleRequestError('agent-1', errorPayload({ turn: 1, step: 1 }), delegate, deps);
    await handleRequestError('agent-1', errorPayload({ turn: 2, step: 1 }), delegate, deps);
    const log = tracker.attemptLog('sess-1');
    expect(log.map((attempt) => attempt.candidateId)).toEqual([PRIMARY, FALLBACK]);
    expect(tracker.attemptsUsed('sess-1')).toBe(2);
    // Bounded by construction: one attempt per ranked candidate.
    await handleRequestError('agent-1', errorPayload({ turn: 3, step: 1 }), delegate, deps);
    expect(tracker.attemptsUsed('sess-1')).toBe(3);
    expect(decisions.get('sess-1')?.candidateId).toBe(FALLBACK);
  });

  it('tool calls cannot execute twice: committed tool deltas never retry', async () => {
    const calls: RecordedCall[] = [];
    const client = new HeimdallClient({
      baseUrl: 'http://heimdall.test',
      apiKey: 'test-key',
      fetch: (async (url: string, init?: RequestInit) => {
        calls.push({ url, init: init ?? {}, body: init?.body });
        if (url.endsWith('/v1/routes')) {
          return new Response(JSON.stringify(routeResultFixture(PRIMARY, [FALLBACK])), { status: 200 });
        }
        if (url.endsWith('/v1/models')) {
          return new Response(JSON.stringify({ tenant: 't', revision: 'r', records: [] }), { status: 200 });
        }
        const encoder = new TextEncoder();
        return new Response(
          new ReadableStream<Uint8Array>({
            start(controller) {
              for (const event of [
                { attempt: 'att_test000001', seq: 0, kind: 'tool_call', callId: 'call_1', name: 'search', argumentsFragment: '{"q":"x"}' },
                { attempt: 'att_test000001', seq: 1, kind: 'error', error: { code: 'PROVIDER_UNAVAILABLE', message: 'down', retryable: true } },
              ]) {
                controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
              }
              controller.enqueue(encoder.encode('data: [DONE]\n\n'));
              controller.close();
            },
          }),
          { status: 200, headers: { 'content-type': 'text/event-stream' } },
        );
      }) as typeof globalThis.fetch,
    });
    const tracker = new RecoveryTracker();
    const adapter = new HeimdallAdapter({
      client,
      applicationProfile: 'coding-agent',
      policyRef: 'pol_test000001',
      capabilitiesFor: async () => ({
        candidateId: PRIMARY,
        providerFamily: 'test-family',
        revision: 'rev_test00000001',
        contextWindow: 108000,
        inputModalities: ['text'],
      }),
      currentDecision: () => ({
        candidateId: PRIMARY,
        decisionId: 'dec_test00000001',
        routingState: routeResultFixture(PRIMARY, [FALLBACK]).routingState,
        selectedToolIds: ['search'],
        fallbacks: [FALLBACK],
      }),
      onFirstContent: (sessionId) => {
        if (sessionId !== undefined) tracker.noteCommitted(sessionId);
      },
    });
    // Stream the committed tool call: the adapter signals commitment.
    const chunks: DshStreamChunk[] = [];
    for await (const chunk of adapter.stream({
      provider: 'heimdall',
      model: PRIMARY,
      messages: [{ role: 'user', content: [{ type: 'text', text: 'hi' }] }],
      sessionId: 'sess-1',
    })) {
      chunks.push(chunk);
    }
    expect(chunks.some((chunk) => chunk.type === 'tool-call-delta')).toBe(true);
    // The follow-up request-error for the same session delegates: the committed
    // tool call can never execute twice from a transparent retry.
    let delegated = false;
    const action = await handleRequestError(
      'agent-1',
      errorPayload(),
      async () => {
        delegated = true;
        return undefined;
      },
      {
        getSessionKey: () => 'sess-1',
        currentDecision: (key: string) =>
          key === 'sess-1'
            ? {
                candidateId: PRIMARY,
                decisionId: 'dec_test00000001',
                routingState: routeResultFixture(PRIMARY, [FALLBACK]).routingState,
                selectedToolIds: ['search'],
                fallbacks: [FALLBACK],
              }
            : undefined,
        advanceDecision: () => {
          throw new Error('must not advance after committed tool calls');
        },
        tracker,
      },
    );
    expect(action).toBeUndefined();
    expect(delegated).toBe(true);
    // Exactly one provider invocation happened; nothing redispatched.
    expect(calls.filter((call) => call.url.endsWith('/v1/invocations'))).toHaveLength(1);
  });
});
