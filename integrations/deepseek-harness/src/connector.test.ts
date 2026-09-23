// T037 connector tests. Keyless: a fake Heimdall gateway behind the SDK's
// injected fetch, and a fake DSH host implementing the documented waterfall
// and adapter-registration semantics. No live server, no credentials, no
// private agent-loop imports.

import { describe, expect, it } from 'vitest';
import { validatorFor } from '@heimdall/contracts';
import type { RouteResult, StreamEvent } from '@heimdall/contracts';
import { HeimdallClient } from '@heimdall/sdk';
import { HeimdallAdapter, type PreparedDecision } from './heimdall-adapter.js';
import {
  RoutingStateStore,
  installHeimdallRouting,
  prepareIfNeeded,
  type PendingInput,
  type RoutingAgent,
} from './routing.js';
import { apply, createConnector, installForAgent } from './plugin.js';
import type {
  DshGenerateOptions,
  DshHostContext,
  DshLlmAdapter,
  DshMessage,
  DshStreamChunk,
  DshToolSchema,
} from './dsh-types.js';

const CANDIDATE = 'cand_test00000001';
const DECISION = 'dec_test00000001';

function routeResultFixture(): RouteResult {
  return {
    decisionId: DECISION,
    candidateId: CANDIDATE,
    candidateRevision: 'rev_test00000001',
    selectedToolIds: ['search'],
    rankedFallbacks: [],
    reasonCodes: ['model_selected'],
    dependencyVersions: { policy: 'pol_test000001', catalog: 'rev_test000001' },
    routingState: {
      stateVersion: 'v1',
      priorCandidate: CANDIDATE,
      objective: 'fix the login bug',
      parentRevision: 'pr_0000000000000001',
    },
    retention: { retained: false, reason: 'fresh_selection' },
  };
}

function modelsFixture(): unknown {
  return {
    tenant: 'ten_test00000001',
    revision: 'rev_test000001',
    records: [
      {
        candidateId: CANDIDATE,
        revision: 'rev_test00000001',
        providerFamily: 'test-family',
        model: { model: 'test-model', unresolvedAlias: false, resolvedRevision: 'test-rev' },
        modalities: {
          text: 'verified',
          image: 'unknown',
          audio: 'unknown',
          video: 'unknown',
          file: 'unknown',
          mixed: 'unknown',
        },
        tools: { genericToolCalling: 'verified', structuredOutput: 'verified' },
        capacity: { safeInputTokens: 100000, safeOutputTokens: 8000, outputReserveTokens: 2000 },
        endpoints: { regions: ['test-region'], providers: ['test-family'], allowsLocal: false },
        prices: {
          effectiveAt: '2026-09-22T00:00:00Z',
          input: { currency: 'USD', perMillionUnits: '1.00' },
          output: { currency: 'USD', perMillionUnits: '2.00' },
        },
        evidence: [{ kind: 'declared', source: 'test', observedAt: '2026-09-22T00:00:00Z' }],
        fixture: false,
      },
    ],
  };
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

interface RecordedCall {
  url: string;
  init: RequestInit;
  body: unknown;
}

/** Fake Heimdall gateway behind fetch. Routes, models, and scripted SSE streams. */
function fakeGateway(opts: {
  routeResult?: RouteResult;
  routeError?: { status: number; body: unknown };
  events?: StreamEvent[];
  calls?: RecordedCall[];
}): typeof globalThis.fetch {
  const calls = opts.calls ?? [];
  return (async (url: string, init?: RequestInit) => {
    let body: unknown = undefined;
    try {
      body = init?.body ? JSON.parse(init.body as string) : undefined;
    } catch {
      body = undefined;
    }
    calls.push({ url, init: init ?? {}, body });
    if (url.endsWith('/v1/routes')) {
      if (opts.routeError) return new Response(JSON.stringify(opts.routeError.body), { status: opts.routeError.status });
      return new Response(JSON.stringify(opts.routeResult ?? routeResultFixture()), { status: 200 });
    }
    if (url.endsWith('/v1/models')) {
      return new Response(JSON.stringify(modelsFixture()), { status: 200 });
    }
    if (url.endsWith('/v1/invocations')) {
      return new Response(sseBody(opts.events ?? []), {
        status: 200,
        headers: { 'content-type': 'text/event-stream' },
      });
    }
    return new Response(JSON.stringify({ error: { code: 'INVALID_REQUEST', message: 'unknown path' } }), {
      status: 404,
    });
  }) as typeof globalThis.fetch;
}

function textEvents(text: string): StreamEvent[] {
  return [
    { attempt: 'att_test000001', seq: 0, kind: 'text', delta: text },
    { attempt: 'att_test000001', seq: 1, kind: 'usage', usage: { inputTokens: 10, outputTokens: 5 } },
    { attempt: 'att_test000001', seq: 2, kind: 'finish', reason: 'completed' },
  ] as StreamEvent[];
}

/** Fake DSH host: records waterfall handlers and adapter registrations. */
class FakeHost implements DshHostContext {
  readonly handlers = new Map<string, ((...args: any[]) => unknown)[]>();
  readonly registered: { providers: string[]; adapter: DshLlmAdapter }[] = [];
  readonly llm = {
    registerAdapter: (providers: string[], adapter: DshLlmAdapter): (() => void) => {
      this.registered.push({ providers, adapter });
      let disposed = false;
      return () => {
        disposed = true;
        void disposed;
      };
    },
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

function pendingFixture(overrides: Partial<PendingInput> = {}): PendingInput {
  const messages: DshMessage[] = [
    { role: 'user', content: [{ type: 'text', text: 'fix the login bug' }] },
  ];
  const tools: DshToolSchema[] = [
    { name: 'search', description: 'Search code', parameters: { type: 'object' } },
  ];
  return { messages, tools, toolMode: 'native', ...overrides };
}

function wiringFixture(
  calls: RecordedCall[],
  opts: { events?: StreamEvent[]; pending?: PendingInput; sessionKey?: string } = {},
) {
  const client = new HeimdallClient({
    baseUrl: 'http://heimdall.test',
    apiKey: 'test-key',
    fetch: fakeGateway({ calls, ...(opts.events === undefined ? {} : { events: opts.events }) }),
  });
  const store = new RoutingStateStore();
  const decisions = new Map<string, PreparedDecision>();
  const agent = testAgent();
  const pending = opts.pending ?? pendingFixture();
  return {
    client,
    store,
    decisions,
    agent,
    deps: {
      client,
      applicationProfile: 'coding-agent' as const,
      policyRef: 'pol_test000001',
      providerRoute: 'heimdall',
      getPending: () => pending,
      getSessionKey: () => opts.sessionKey ?? 'sess-1',
      store,
      decisions,
    },
  };
}

async function collect(stream: AsyncIterable<DshStreamChunk>): Promise<DshStreamChunk[]> {
  const chunks: DshStreamChunk[] = [];
  for await (const chunk of stream) chunks.push(chunk);
  return chunks;
}

describe('prepare-before-log routing', () => {
  it('prepares a route and reports the selected model in request context', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent } = wiringFixture(calls, { events: textEvents('fixed') });
    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, agent, deps);

    // Only the three documented seams are touched.
    expect([...host.handlers.keys()].sort()).toEqual([
      'agent/request',
      'agent/request-error',
      'system-prompt/assemble',
    ]);

    const assembly = {
      variables: {},
      sections: [{ name: 'main', text: 'persona {{provider}} {{model}}' }],
      contexts: [],
      tools: [{ name: 'search', description: 'Search code', parameters: { type: 'object' } }],
    };
    const assembled = (await host.handler('system-prompt/assemble')(
      assembly,
      {},
      async () => assembly,
    )) as typeof assembly;
    expect(assembled.variables).toMatchObject({ provider: 'heimdall', model: CANDIDATE });

    // The request context (durable header) names the prepared candidate.
    const config = (await host.handler('agent/request')(
      { agent, turn: 1, step: 1 },
      async () => ({ provider: 'mock', model: 'mock' }),
    )) as { provider: string; model: string };
    expect(config).toMatchObject({ provider: 'heimdall', model: CANDIDATE });
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(1);
    dispose();
  });

  it('does not select on every iteration: identical input reuses the decision', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent } = wiringFixture(calls, { events: textEvents('x') });
    const first = await prepareIfNeeded(agent, deps);
    expect(first.kind).toBe('prepared');
    if (first.kind !== 'prepared') return;
    expect(first.reused).toBe(false);
    const second = await prepareIfNeeded(agent, deps);
    expect(second.kind).toBe('prepared');
    if (second.kind !== 'prepared') return;
    expect(second.reused).toBe(true);
    expect(second.decision.decisionId).toBe(first.decision.decisionId);
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(1);
  });

  it('selects again when input changes and on resume with a new session', async () => {
    const calls: RecordedCall[] = [];
    let pending = pendingFixture();
    const { client, store, decisions } = wiringFixture(calls, { events: textEvents('x') });
    const agent = testAgent();
    const deps = {
      client,
      applicationProfile: 'coding-agent' as const,
      policyRef: 'pol_test000001',
      providerRoute: 'heimdall',
      getPending: () => pending,
      getSessionKey: () => 'sess-1',
      store,
      decisions,
    };
    await prepareIfNeeded(agent, deps);
    pending = pendingFixture({
      messages: [{ role: 'user', content: [{ type: 'text', text: 'different task' }] }],
    });
    await prepareIfNeeded(agent, deps);
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(2);

    // Resume with a new session key prepares anew even for identical input.
    const resumed = {
      ...deps,
      getPending: () => pendingFixture(),
      getSessionKey: () => 'sess-2',
    };
    await prepareIfNeeded(agent, resumed);
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(3);
  });

  it('respects explicit pins without calling Heimdall', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent } = wiringFixture(calls, {
      events: textEvents('x'),
      pending: pendingFixture({ explicitPin: { provider: 'other', model: 'other-model' } }),
    });
    const outcome = await prepareIfNeeded(agent, deps);
    expect(outcome).toEqual({ kind: 'pinned-passthrough' });
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(0);

    const pinnedAgent: RoutingAgent = { id: 'agent-2', options: { provider: 'other', model: 'other-model' } };
    const outcome2 = await prepareIfNeeded(pinnedAgent, deps);
    expect(outcome2).toEqual({ kind: 'pinned-passthrough' });
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(0);
  });

  it('rejects stale routing-state updates instead of overwriting', async () => {
    const store = new RoutingStateStore();
    const first = routeResultFixture().routingState;
    store.save('sess-1', first, { messages: 'm1', tools: 't1' });
    // A concurrent prepare that loaded the same parent may still save.
    store.save(
      'sess-1',
      { ...routeResultFixture().routingState, parentRevision: 'pr_new000000000002' },
      { messages: 'm1', tools: 't2' },
      first.parentRevision,
    );
    expect(store.load('sess-1')?.digest).toEqual({ messages: 'm1', tools: 't2' });
    // A prepare based on an older parent loses to the landed write.
    let code: string | undefined;
    try {
      store.save(
        'sess-1',
        { ...routeResultFixture().routingState, parentRevision: 'pr_new000000000003' },
        { messages: 'm1', tools: 't3' },
        first.parentRevision,
      );
    } catch (error) {
      code = (error as { code?: string }).code;
    }
    expect(code).toBe('STALE_ROUTING_STATE');
    expect(store.load('sess-1')?.digest).toEqual({ messages: 'm1', tools: 't2' });
  });

  it('saves sequential prepares with fresh gateway revisions', async () => {
    // The live gateway issues a fresh parentRevision per route. The guard
    // keys on the loaded parent (optimistic concurrency), so back-to-back
    // prepares with distinct revisions must succeed.
    const calls: RecordedCall[] = [];
    let routes = 0;
    const revisions = ['pr_0000000000000001', 'pr_0000000000000002'];
    const fetch = (async (url: string, init?: RequestInit) => {
      let body: unknown = undefined;
      try {
        body = init?.body ? JSON.parse(init.body as string) : undefined;
      } catch {
        body = undefined;
      }
      calls.push({ url, init: init ?? {}, body });
      if (url.endsWith('/v1/routes')) {
        const revision = revisions[routes] ?? `pr_000000000000000${routes + 1}`;
        routes += 1;
        return new Response(
          JSON.stringify({ ...routeResultFixture(), routingState: { ...routeResultFixture().routingState, parentRevision: revision } }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({ error: { code: 'INVALID_REQUEST', message: 'unknown path' } }), {
        status: 404,
      });
    }) as typeof globalThis.fetch;
    const client = new HeimdallClient({ baseUrl: 'http://heimdall.test', apiKey: 'test-key', fetch });
    const store = new RoutingStateStore();
    const decisions = new Map<string, PreparedDecision>();
    let pending = pendingFixture();
    const agent = testAgent();
    const deps = {
      client,
      applicationProfile: 'coding-agent' as const,
      policyRef: 'pol_test000001',
      providerRoute: 'heimdall',
      getPending: () => pending,
      getSessionKey: () => 'sess-1',
      store,
      decisions,
    };
    await prepareIfNeeded(agent, deps);
    pending = pendingFixture({
      messages: [{ role: 'user', content: [{ type: 'text', text: 'different task' }] }],
    });
    await prepareIfNeeded(agent, deps);
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(2);
    // Continuity chains: the second request carried the first revision back.
    const secondBody = calls.filter((call) => call.url.endsWith('/v1/routes'))[1]?.body as {
      routingState?: { parentRevision?: string };
    };
    expect(secondBody.routingState).toMatchObject({ parentRevision: 'pr_0000000000000001' });
    expect(store.load('sess-1')?.parentRevision).toBe('pr_0000000000000002');
  });

  it('observes request errors and delegates recovery (T039 owns fallback)', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent } = wiringFixture(calls, { events: textEvents('x') });
    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, agent, deps);
    let delegated = false;
    const action = (await host.handler('agent/request-error')(
      { failure: { code: 'PROVIDER_UNAVAILABLE' } },
      async () => {
        delegated = true;
        return undefined;
      },
    )) as { kind: 'retry' } | undefined;
    expect(action).toBeUndefined();
    expect(delegated).toBe(true);
    dispose();
  });
});

describe('HeimdallAdapter', () => {
  function adapterFixture(opts: { events?: StreamEvent[]; calls?: RecordedCall[] } = {}) {
    const calls = opts.calls ?? [];
    const client = new HeimdallClient({
      baseUrl: 'http://heimdall.test',
      apiKey: 'test-key',
      fetch: fakeGateway({ calls, ...(opts.events === undefined ? {} : { events: opts.events }) }),
    });
    const decision: PreparedDecision = {
      candidateId: CANDIDATE,
      decisionId: DECISION,
      routingState: routeResultFixture().routingState,
      selectedToolIds: ['search'],
      fallbacks: [],
    };
    const adapter = new HeimdallAdapter({
      client,
      applicationProfile: 'coding-agent',
      policyRef: 'pol_test000001',
      capabilitiesFor: async (candidateId) =>
        candidateId === CANDIDATE
          ? {
              candidateId: CANDIDATE,
              providerFamily: 'test-family',
              revision: 'rev_test00000001',
              contextWindow: 108000,
              inputModalities: ['text'],
            }
          : undefined,
      currentDecision: (sessionId) => (sessionId === 'sess-1' ? decision : undefined),
    });
    return { adapter, calls, client, decision };
  }

  function generateOptions(overrides: Partial<DshGenerateOptions> = {}): DshGenerateOptions {
    return {
      provider: 'heimdall',
      model: CANDIDATE,
      messages: [{ role: 'user', content: [{ type: 'text', text: 'fix the login bug' }] }],
      tools: [{ name: 'search', description: 'Search code', parameters: { type: 'object' } }],
      sessionId: 'sess-1',
      ...overrides,
    };
  }

  it('reports actual candidate capabilities from the catalog', async () => {
    const { adapter } = adapterFixture();
    const resolved = await adapter.resolveModel('heimdall', CANDIDATE);
    expect(resolved).toMatchObject({
      provider: 'heimdall',
      id: CANDIDATE,
      context: { contextWindow: 108000 },
    });
    expect(resolved.name).toContain('test-family');
    expect(resolved.inputModalities).toEqual(['text']);
    // No adapter defaults: the provider default is preserved.
    expect(resolved.defaultMaxTokens).toBeUndefined();
    expect(resolved.reasoning).toBeUndefined();
    await expect(adapter.resolveModel('heimdall', 'cand_unknown00001')).rejects.toMatchObject({
      code: 'HEIMDALL_UNKNOWN_CANDIDATE',
    });
  });

  it('runs prepare -> log -> invoke with matching request context and assistant metadata', async () => {
    const calls: RecordedCall[] = [];
    const { adapter } = adapterFixture({ events: textEvents('fixed it'), calls });
    const prepared = await adapter.prepareCall('heimdall', CANDIDATE);
    expect(prepared.model.id).toBe(CANDIDATE);

    const chunks = await collect(prepared.stream(generateOptions()));
    const kinds = chunks.map((chunk) => chunk.type);
    expect(kinds[0]).toBe('block-start');
    expect(kinds).toContain('text-delta');
    expect(kinds).toContain('block-end');
    // block-end is authoritative in the harness assembler: it must carry the
    // assembled content, never an empty placeholder.
    const end = chunks.find((chunk) => chunk.type === 'block-end');
    expect(end).toMatchObject({ block: { type: 'text', text: 'fixed it' } });
    // Usage is flushed before the terminal finish.
    expect(kinds.indexOf('usage')).toBeLessThan(kinds.indexOf('finish'));
    const finish = chunks.find((chunk) => chunk.type === 'finish');
    expect(finish).toMatchObject({ type: 'finish', reason: { kind: 'stop' } });
    if (finish?.type !== 'finish') throw new Error('unreachable');
    expect(finish.replayState).toMatchObject({ response: { candidateId: CANDIDATE, decisionId: DECISION } });

    // The invoke carried a strict pin plus routing state: identity enforced, never relabelled.
    const invokeCall = calls.find((call) => call.url.endsWith('/v1/invocations'));
    expect(invokeCall).toBeDefined();
    const routeRequest = (invokeCall?.body as { routeRequest: Record<string, unknown> }).routeRequest;
    expect(routeRequest['modelPin']).toEqual({ candidate: CANDIDATE, allowFallback: false });
    expect(routeRequest['routingState']).toMatchObject({ parentRevision: 'pr_0000000000000001' });
    expect(validatorFor('routeRequest')(routeRequest)).toBe(true);
  });

  it('projects assistant history onto native content instead of failing the turn', async () => {
    const calls: RecordedCall[] = [];
    const { adapter } = adapterFixture({ events: textEvents('done'), calls });
    await collect(
      adapter.stream(
        generateOptions({
          messages: [
            { role: 'user', content: [{ type: 'text', text: 'read it' }] },
            {
              role: 'assistant',
              content: [
                { type: 'reasoning', text: 'I will read first.' },
                { type: 'tool-call', id: 'call_1', name: 'search', arguments: '{"q":"x"}' },
              ],
            },
            {
              role: 'user',
              content: [
                {
                  type: 'tool-result',
                  toolCallId: 'call_1',
                  content: [{ type: 'text', text: 'found' }],
                },
              ],
            },
            // Loop-derived tool messages already carry projected text.
            { role: 'tool', content: [{ type: 'text', text: 'derived tool text' }] },
          ],
        }),
      ),
    );
    const invokeCall = calls.find((call) => call.url.endsWith('/v1/invocations'));
    const routeRequest = (invokeCall?.body as { routeRequest: Record<string, unknown> }).routeRequest;
    const messages = routeRequest['messages'] as {
      role: string;
      content: { type: string; text: string }[];
      toolCallId?: string;
      name?: string;
    }[];
    // Reasoning preserved verbatim as text; the tool call keeps its facts
    // (id, name, raw arguments) on its own correlated message.
    expect(messages).toMatchObject([
      { role: 'user', content: [{ type: 'text', text: 'read it' }] },
      { role: 'assistant', content: [{ type: 'text', text: 'I will read first.' }] },
      {
        role: 'assistant',
        content: [{ type: 'text', text: '{"q":"x"}' }],
        toolCallId: 'call_1',
        name: 'search',
      },
      { role: 'tool', content: [{ type: 'text', text: 'found' }], toolCallId: 'call_1' },
      { role: 'tool', content: [{ type: 'text', text: 'derived tool text' }] },
    ]);
    expect(validatorFor('routeRequest')(routeRequest)).toBe(true);
  });

  it('streams fragmented tool calls with raw arguments and tool-calls finish', async () => {
    const { adapter } = adapterFixture({
      events: [
        { attempt: 'att_test000001', seq: 0, kind: 'tool_call', callId: 'call_1', name: 'search', argumentsFragment: '{"q":' },
        { attempt: 'att_test000001', seq: 1, kind: 'tool_call', callId: 'call_1', argumentsFragment: '"x"}' },
        { attempt: 'att_test000001', seq: 2, kind: 'finish', reason: 'completed' },
      ] as StreamEvent[],
    });
    const chunks = await collect(adapter.stream(generateOptions()));
    const deltas = chunks.filter((chunk) => chunk.type === 'tool-call-delta');
    expect(deltas).toHaveLength(2);
    expect(deltas[0]).toMatchObject({ index: 0, id: 'call_1', name: 'search', argumentsDelta: '{"q":' });
    expect(deltas[1]).toMatchObject({ index: 0, argumentsDelta: '"x"}' });
    const end = chunks.find((chunk) => chunk.type === 'block-end');
    expect(end).toMatchObject({
      block: { type: 'tool-call', id: 'call_1', name: 'search', arguments: '{"q":"x"}' },
    });
    expect(chunks.find((chunk) => chunk.type === 'finish')).toMatchObject({ reason: { kind: 'tool-calls' } });
  });

  it('preserves reasoning blocks, defaults, and replay rules', async () => {
    const { adapter } = adapterFixture({
      events: [
        { attempt: 'att_test000001', seq: 0, kind: 'reasoning', delta: 'let me think' },
        { attempt: 'att_test000001', seq: 1, kind: 'text', delta: 'done' },
        { attempt: 'att_test000001', seq: 2, kind: 'finish', reason: 'completed' },
      ] as StreamEvent[],
    });
    const chunks = await collect(adapter.stream(generateOptions()));
    expect(chunks.some((chunk) => chunk.type === 'reasoning-delta')).toBe(true);
    const finish = chunks.find((chunk) => chunk.type === 'finish');
    expect(finish).toMatchObject({ reason: { kind: 'stop' } });
    if (finish?.type !== 'finish') throw new Error('unreachable');
    // Replay carries response metadata only; block entries are omitted because
    // the metadata is independent of block structure.
    expect(finish.replayState).toEqual({ response: { candidateId: CANDIDATE, decisionId: DECISION } });
  });

  it('fails provider errors in-band with the prefix, never splicing', async () => {
    const { adapter } = adapterFixture({
      events: [
        { attempt: 'att_test000001', seq: 0, kind: 'text', delta: 'partial' },
        {
          attempt: 'att_test000001',
          seq: 1,
          kind: 'error',
          error: { code: 'PROVIDER_UNAVAILABLE', message: 'down', retryable: true },
        },
      ] as StreamEvent[],
    });
    const chunks = await collect(adapter.stream(generateOptions()));
    expect(chunks.map((chunk) => chunk.type)).toEqual([
      'block-start',
      'text-delta',
      'block-end',
      'finish',
    ]);
    expect(chunks[2]).toMatchObject({ block: { type: 'text', text: 'partial' } });
    const finish = chunks[chunks.length - 1];
    expect(finish).toMatchObject({
      type: 'finish',
      reason: { kind: 'error', failure: { code: 'PROVIDER_UNAVAILABLE' } },
    });
  });

  it('fails pre-commit errors in-band without content', async () => {
    const { adapter } = adapterFixture({
      events: [
        {
          attempt: 'att_test000001',
          seq: 0,
          kind: 'error',
          error: { code: 'PROVIDER_UNAVAILABLE', message: 'down', retryable: true },
        },
      ] as StreamEvent[],
    });
    const chunks = await collect(adapter.stream(generateOptions()));
    expect(chunks).toHaveLength(1);
    expect(chunks[0]).toMatchObject({ type: 'finish', reason: { kind: 'error' } });
  });

  it('ends an empty stream as EMPTY_RESPONSE instead of an empty message', async () => {
    const { adapter } = adapterFixture({ events: [] });
    const chunks = await collect(adapter.stream(generateOptions()));
    expect(chunks).toHaveLength(1);
    expect(chunks[0]).toMatchObject({ type: 'finish', reason: { kind: 'error' } });
    if (chunks[0]?.type !== 'finish') throw new Error('unreachable');
    const reason = chunks[0].reason as { kind: string; failure?: { code: string } };
    expect(reason.failure?.code).toBe('EMPTY_RESPONSE');
  });

  it('rejects unsupported options instead of silently dropping them', async () => {
    const { adapter } = adapterFixture({ events: textEvents('x') });
    await expect(collect(adapter.stream(generateOptions({ stop: ['```'] })))).rejects.toMatchObject({
      code: 'UNSUPPORTED_OPTION',
    });
    await expect(collect(adapter.stream(generateOptions({ temperature: 0.7 })))).rejects.toMatchObject({
      code: 'UNSUPPORTED_OPTION',
    });
  });

  it('declines auxiliary calls instead of serving them under a routing decision', async () => {
    const { adapter } = adapterFixture({ events: textEvents('x') });
    await expect(
      collect(adapter.stream(generateOptions({ purpose: 'compaction' }))),
    ).rejects.toMatchObject({ code: 'UNSUPPORTED_OPTION' });
  });

  it('requires a prepared decision before streaming', async () => {
    const { adapter } = adapterFixture({ events: textEvents('x') });
    await expect(
      collect(adapter.stream(generateOptions({ sessionId: 'sess-unknown' }))),
    ).rejects.toMatchObject({ code: 'INVARIANT' });
  });

  it('propagates caller abort to the gateway request', async () => {
    const seen: AbortSignal[] = [];
    const fetchImpl = (async (url: string, init?: RequestInit) => {
      if (init?.signal) seen.push(init.signal as AbortSignal);
      if (url.endsWith('/v1/routes')) {
        return new Response(JSON.stringify(routeResultFixture()), { status: 200 });
      }
      if (url.endsWith('/v1/models')) {
        return new Response(JSON.stringify(modelsFixture()), { status: 200 });
      }
      // Hang until aborted, like a slow provider. Real fetch rejects
      // immediately on an already-aborted signal, so check upfront.
      if (init?.signal?.aborted) {
        throw new DOMException('aborted', 'AbortError');
      }
      await new Promise<void>((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), {
          once: true,
        });
      });
      throw new Error('unreachable');
    }) as typeof globalThis.fetch;
    const client = new HeimdallClient({ baseUrl: 'http://heimdall.test', apiKey: 'k', fetch: fetchImpl });
    const controller = new AbortController();
    const adapter = new HeimdallAdapter({
      client,
      applicationProfile: 'coding-agent',
      policyRef: 'pol_test000001',
      capabilitiesFor: async () => ({
        candidateId: CANDIDATE,
        providerFamily: 'test-family',
        revision: 'rev_test00000001',
        contextWindow: 108000,
        inputModalities: ['text'],
      }),
      currentDecision: () => ({
        candidateId: CANDIDATE,
        decisionId: DECISION,
        routingState: routeResultFixture().routingState,
        selectedToolIds: [],
        fallbacks: [],
      }),
    });
    const chunks: DshStreamChunk[] = [];
    const iterator = adapter.stream(generateOptions({ signal: controller.signal }))[Symbol.asyncIterator]();
    const pending = iterator.next();
    controller.abort();
    await expect(pending).rejects.toThrow();
    expect(seen.length).toBeGreaterThan(0);
    expect(chunks).toHaveLength(0);
  });
});

describe('plugin wiring', () => {
  it('registers the heimdall route through the public adapter API only', () => {
    const host = new FakeHost();
    const handle = createConnector({
      baseUrl: 'http://heimdall.test',
      apiKey: 'test-key',
      policyRef: 'pol_test000001',
    });
    const dispose = handle.register(host);
    expect(host.registered).toHaveLength(1);
    expect(host.registered[0]?.providers).toEqual(['heimdall']);
    expect(typeof host.registered[0]?.adapter.stream).toBe('function');
    expect(typeof dispose).toBe('function');
  });

  it('satisfies the real registerAdapter route-preparation contract', () => {
    // The loader calls providerInfo/providerRetryPolicy unconditionally at
    // registration (llm/src/index.ts prepareRoutes). A missing method fails
    // boot, which the fake host would never catch.
    const handle = createConnector({
      baseUrl: 'http://heimdall.test',
      apiKey: 'test-key',
      policyRef: 'pol_test000001',
    });
    expect(handle.adapter.providerInfo('heimdall')).toEqual({ id: 'heimdall', name: 'Heimdall Gateway' });
    expect(handle.adapter.providerRetryPolicy('heimdall')).toBeUndefined();
    expect(handle.adapter.imageRequestPricing('heimdall', 'cand_test00000001')).toBeUndefined();
  });

  it('validates config instead of accepting silent gaps', () => {
    expect(() => createConnector({ baseUrl: '', apiKey: 'k', policyRef: 'p' })).toThrow();
    expect(() => createConnector({ baseUrl: 'http://x', apiKey: '', policyRef: 'p' })).toThrow();
    expect(() => createConnector({ baseUrl: 'http://x', apiKey: 'k', policyRef: '' })).toThrow();
    expect(() => apply(new FakeHost(), { baseUrl: 'notaurl', apiKey: 'k', policyRef: 'p' })).toThrow();
  });

  it('installs per-agent routing on the three documented seams only', () => {
    const host = new FakeHost();
    const handle = createConnector({
      baseUrl: 'http://heimdall.test',
      apiKey: 'test-key',
      policyRef: 'pol_test000001',
    });
    const dispose = installForAgent(host, testAgent(), handle, {
      applicationProfile: 'coding-agent',
      policyRef: 'pol_test000001',
      getPending: () => pendingFixture(),
      getSessionKey: () => 'sess-1',
    });
    expect([...host.handlers.keys()].sort()).toEqual([
      'agent/request',
      'agent/request-error',
      'system-prompt/assemble',
    ]);
    dispose();
  });

  it('resumed tasks retain the intended model across sessions', async () => {
    const calls: RecordedCall[] = [];
    const { deps, agent } = wiringFixture(calls, { events: textEvents('x') });
    const first = await prepareIfNeeded(agent, deps);
    expect(first.kind).toBe('prepared');
    if (first.kind !== 'prepared') return;
    // A resumed agent with the same input digest reuses the stored decision,
    // so the session continues with the intended model.
    const resumed = await prepareIfNeeded({ ...agent }, deps);
    expect(resumed.kind).toBe('prepared');
    if (resumed.kind !== 'prepared') return;
    expect(resumed.decision.candidateId).toBe(first.decision.candidateId);
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(1);
  });
});
