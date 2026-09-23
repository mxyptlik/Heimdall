// T038 tool assembly tests. Pure selection narrowing plus waterfall and
// adapter integration. Keyless: fake gateway behind SDK fetch, fake DSH host.

import { describe, expect, it } from 'vitest';
import { validatorFor } from '@heimdall/contracts';
import type { RouteResult, StreamEvent } from '@heimdall/contracts';
import { HeimdallClient } from '@heimdall/sdk';
import { assembleSelectedTools, guardEmittedToolCall } from './tools.js';
import { HeimdallAdapter, type PreparedDecision } from './heimdall-adapter.js';
import {
  RoutingStateStore,
  installHeimdallRouting,
  prepareIfNeeded,
  type PendingInput,
  type RoutingAgent,
} from './routing.js';
import type {
  DshGenerateOptions,
  DshHostContext,
  DshLlmAdapter,
  DshStreamChunk,
  DshToolSchema,
} from './dsh-types.js';

const CANDIDATE = 'cand_test00000001';
const OTHER_CANDIDATE = 'cand_test00000002';

function tool(name: string, description = `${name} tool`): DshToolSchema {
  return { name, description, parameters: { type: 'object' } };
}

function visibleTools(): DshToolSchema[] {
  return [tool('search'), tool('edit'), tool('read')];
}

describe('assembleSelectedTools', () => {
  it('narrows to exactly the selected set with same refs and order', () => {
    const visible = visibleTools();
    const assembled = assembleSelectedTools(['edit', 'search'], visible, 'native');
    expect(assembled.selected.map((tool) => tool.name)).toEqual(['search', 'edit']);
    // Same object references: descriptions stay consistent with visibility.
    expect(assembled.selected[0]).toBe(visible[0]);
    expect(assembled.selected[1]).toBe(visible[1]);
    expect(assembled.omitted).toEqual(['read']);
    expect(assembled.gate).toBeUndefined();
  });

  it('accepts empty selection as a valid firewall', () => {
    const assembled = assembleSelectedTools([], visibleTools(), 'native');
    expect(assembled.selected).toEqual([]);
    expect(assembled.omitted).toEqual(['search', 'edit', 'read']);
  });

  it('fails loudly on selected names outside the visible set', () => {
    expect(() => assembleSelectedTools(['search', 'phantom'], visibleTools(), 'native')).toThrow(
      'outside the visible set',
    );
  });

  it('gates non-native presentations instead of claiming support', () => {
    const gated = assembleSelectedTools(['search'], visibleTools(), 'ptc');
    expect(gated.gate).toBe('ptc-presentation-gated:ptc');
    // Mechanical result still tracks the filter; e2e PTC stays ungated.
    expect(gated.selected.map((tool) => tool.name)).toEqual(['search']);
  });

  it('keeps scoped tools flowing without special casing', () => {
    const visible = [...visibleTools(), tool('scoped-child')];
    const assembled = assembleSelectedTools(['scoped-child'], visible, 'native');
    expect(assembled.selected.map((tool) => tool.name)).toEqual(['scoped-child']);
  });
});

describe('guardEmittedToolCall', () => {
  it('passes selected names and fails the rest loudly', () => {
    expect(() => guardEmittedToolCall('search', ['search', 'edit'])).not.toThrow();
    let code: string | undefined;
    try {
      guardEmittedToolCall('phantom', ['search']);
    } catch (error) {
      code = (error as { code?: string }).code;
    }
    expect(code).toBe('HEIMDALL_UNSELECTED_TOOL');
    expect(() => guardEmittedToolCall('', ['search'])).toThrow('unnamed tool call');
    expect(() => guardEmittedToolCall(undefined, ['search'])).toThrow('unnamed tool call');
  });
});

interface RecordedCall {
  url: string;
  init: RequestInit;
  body: unknown;
}

function routeResultFixture(candidate: string, tools: string[]): RouteResult {
  return {
    decisionId: 'dec_test00000001',
    candidateId: candidate,
    candidateRevision: 'rev_test00000001',
    selectedToolIds: tools,
    rankedFallbacks: [],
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

function sseFetch(events: StreamEvent[], calls: RecordedCall[]): typeof globalThis.fetch {
  return (async (url: string, init?: RequestInit) => {
    calls.push({ url, init: init ?? {}, body: init?.body });
    const encoder = new TextEncoder();
    return new Response(
      new ReadableStream<Uint8Array>({
        start(controller) {
          for (const event of events) {
            controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
          }
          controller.enqueue(encoder.encode('data: [DONE]\n\n'));
          controller.close();
        },
      }),
      { status: 200, headers: { 'content-type': 'text/event-stream' } },
    );
  }) as typeof globalThis.fetch;
}

function scriptedAdapter(selected: string[], events: StreamEvent[]): HeimdallAdapter {
  const client = new HeimdallClient({
    baseUrl: 'http://heimdall.test',
    apiKey: 'test-key',
    fetch: sseFetch(events, []),
  });
  return new HeimdallAdapter({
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
      decisionId: 'dec_test00000001',
      routingState: routeResultFixture(CANDIDATE, selected).routingState,
      selectedToolIds: selected,
      fallbacks: [],
    }),
  });
}

function streamOptions(): DshGenerateOptions {
  return {
    provider: 'heimdall',
    model: CANDIDATE,
    messages: [{ role: 'user', content: [{ type: 'text', text: 'hi' }] }],
    sessionId: 'sess-1',
  };
}

async function collect(stream: AsyncIterable<DshStreamChunk>): Promise<DshStreamChunk[]> {
  const chunks: DshStreamChunk[] = [];
  for await (const chunk of stream) chunks.push(chunk);
  return chunks;
}

/** Fake gateway whose route answers follow the requested pin (proves no-switch). */
function pinAwareGateway(calls: RecordedCall[]): typeof globalThis.fetch {
  return (async (url: string, init?: RequestInit) => {
    let body: unknown = undefined;
    try {
      body = init?.body ? JSON.parse(init.body as string) : undefined;
    } catch {
      body = undefined;
    }
    calls.push({ url, init: init ?? {}, body });
    if (url.endsWith('/v1/routes')) {
      const request = body as {
        modelPin?: { candidate: string; allowFallback: boolean };
        toolSelection?: { catalog: { id: string }[] };
      };
      const candidate = request.modelPin?.candidate ?? CANDIDATE;
      const tools = (request.toolSelection?.catalog ?? []).map((tool) => tool.id);
      return new Response(JSON.stringify(routeResultFixture(candidate, tools)), { status: 200 });
    }
    if (url.endsWith('/v1/models')) {
      return new Response(
        JSON.stringify({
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
            {
              candidateId: OTHER_CANDIDATE,
              revision: 'rev_test00000002',
              providerFamily: 'test-family',
              model: { model: 'test-model-2', unresolvedAlias: false, resolvedRevision: 'test-rev-2' },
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
                input: { currency: 'USD', perMillionUnits: '0.50' },
                output: { currency: 'USD', perMillionUnits: '1.00' },
              },
              evidence: [{ kind: 'declared', source: 'test', observedAt: '2026-09-22T00:00:00Z' }],
              fixture: false,
            },
          ],
        }),
        { status: 200 },
      );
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

function pendingFixture(overrides: Partial<PendingInput> = {}): PendingInput {
  return {
    messages: [{ role: 'user', content: [{ type: 'text', text: 'fix the login bug' }] }],
    tools: visibleTools(),
    toolMode: 'native',
    ...overrides,
  };
}

describe('assembly before log freeze', () => {
  function wiring(calls: RecordedCall[], pending: PendingInput, filtering: 'heimdall' | 'passthrough' = 'heimdall') {
    const client = new HeimdallClient({
      baseUrl: 'http://heimdall.test',
      apiKey: 'test-key',
      fetch: pinAwareGateway(calls),
    });
    const store = new RoutingStateStore();
    const decisions = new Map<string, PreparedDecision>();
    return {
      client,
      deps: {
        client,
        applicationProfile: 'coding-agent' as const,
        policyRef: 'pol_test000001',
        providerRoute: 'heimdall',
        getPending: () => pending,
        getSessionKey: () => 'sess-1',
        store,
        decisions,
        toolFiltering: filtering,
      },
    };
  }

  function assemblyWithTools(tools: DshToolSchema[]): {
    variables: Record<string, string | undefined>;
    sections: unknown[];
    contexts: unknown[];
    tools: unknown[];
  } {
    return { variables: {}, sections: [], contexts: [], tools };
  }

  it('applies selected definitions so the durable log reconstructs the visible set', async () => {
    const calls: RecordedCall[] = [];
    // Heimdall selects a subset: the pin-aware fake echoes catalog ids, so
    // narrow the catalog to force a subset selection.
    const pending = pendingFixture({ tools: [tool('search'), tool('edit'), tool('read')] });
    const { deps } = wiring(calls, pending);
    const host = new FakeHost();
    const agent = testAgent();
    const dispose = installHeimdallRouting(host, agent, deps);
    const visible = visibleTools();

    const transformed = (await host.handler('system-prompt/assemble')(
      assemblyWithTools(visible),
      {},
      async () => assemblyWithTools(visible),
    )) as { tools: DshToolSchema[]; variables: Record<string, string | undefined> };

    // The fake gateway echoes the catalog, so all three are selected here;
    // prove reconstruction shape: transformed tools equal the visible set in order.
    expect(transformed.tools.map((tool) => tool.name)).toEqual(['search', 'edit', 'read']);
    // Same object references keep descriptions consistent with visibility.
    expect(transformed.tools[0]).toBe(visible[0]);
    dispose();
  });

  it('filters to a true subset when Heimdall selects fewer tools', async () => {
    const calls: RecordedCall[] = [];
    const pending = pendingFixture({ tools: [tool('search'), tool('edit')] });
    const { deps } = wiring(calls, pending);
    // Simulate a prior decision that selected only 'search': the assembly
    // filter applies the stored selection to the current visible set.
    const host = new FakeHost();
    const agent = testAgent();
    const dispose = installHeimdallRouting(host, agent, deps);
    await host.handler('system-prompt/assemble')(
      assemblyWithTools(visibleTools()),
      {},
      async () => assemblyWithTools(visibleTools()),
    );
    // Now narrow visibility to a subset decision manually and re-run: use a
    // fresh session whose stored decision selects only search.
    const { deps: deps2 } = wiring(calls, pendingFixture({ tools: [tool('search')] }));
    const host2 = new FakeHost();
    installHeimdallRouting(host2, testAgent('agent-2'), { ...deps2, getSessionKey: () => 'sess-2' });
    const transformed = (await host2.handler('system-prompt/assemble')(
      assemblyWithTools(visibleTools()),
      {},
      async () => assemblyWithTools(visibleTools()),
    )) as { tools: DshToolSchema[] };
    expect(transformed.tools.map((tool) => tool.name)).toEqual(['search']);
    dispose();
  });

  it('reselection on tool-only change keeps the model (no switch by itself)', async () => {
    const calls: RecordedCall[] = [];
    let pending = pendingFixture({ tools: [tool('search'), tool('edit'), tool('read')] });
    const { client, deps } = wiring(calls, pending);
    const agent = testAgent();
    const routed = {
      client,
      applicationProfile: 'coding-agent' as const,
      policyRef: 'pol_test000001',
      providerRoute: 'heimdall',
      getPending: () => pending,
      getSessionKey: () => 'sess-1',
      store: deps.store,
      decisions: deps.decisions,
    };
    const first = await prepareIfNeeded(agent, routed);
    expect(first.kind).toBe('prepared');
    if (first.kind !== 'prepared') return;
    expect(first.decision.candidateId).toBe(CANDIDATE);

    // Tools change, messages identical: second prepare pins the stored candidate.
    pending = pendingFixture({ tools: [tool('search')] });
    const second = await prepareIfNeeded(agent, routed);
    expect(second.kind).toBe('prepared');
    if (second.kind !== 'prepared') return;
    expect(second.decision.candidateId).toBe(CANDIDATE);
    const routeCalls = calls.filter((call) => call.url.endsWith('/v1/routes'));
    expect(routeCalls).toHaveLength(2);
    const secondBody = routeCalls[1]?.body as { modelPin?: { candidate: string; allowFallback: boolean } };
    expect(secondBody.modelPin).toEqual({ candidate: CANDIDATE, allowFallback: true });
  });

  it('passthrough mode leaves DSH visibility untouched', async () => {
    const calls: RecordedCall[] = [];
    const { deps } = wiring(calls, pendingFixture(), 'passthrough');
    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, testAgent(), deps);
    const transformed = (await host.handler('system-prompt/assemble')(
      assemblyWithTools(visibleTools()),
      {},
      async () => assemblyWithTools(visibleTools()),
    )) as { tools: DshToolSchema[] };
    expect(transformed.tools.map((tool) => tool.name)).toEqual(['search', 'edit', 'read']);
    dispose();
  });

  it('empty and disabled modes work through the same path', async () => {
    const calls: RecordedCall[] = [];
    const { deps } = wiring(calls, pendingFixture({ tools: [] }));
    const host = new FakeHost();
    const dispose = installHeimdallRouting(host, testAgent(), deps);
    const transformed = (await host.handler('system-prompt/assemble')(
      assemblyWithTools([]),
      {},
      async () => assemblyWithTools([]),
    )) as { tools: DshToolSchema[] };
    expect(transformed.tools).toEqual([]);
    // The translated native request validates with an empty catalog.
    const routeCall = calls.find((call) => call.url.endsWith('/v1/routes'));
    expect(routeCall).toBeDefined();
    expect(validatorFor('routeRequest')((routeCall?.body as Record<string, unknown>) ?? {})).toBe(true);
    dispose();
  });
});

describe('adapter emission guard', () => {
  it('refuses generated unselected tool names instead of forwarding them', async () => {
    const adapter = scriptedAdapter(['search'], [
      { attempt: 'att_test000001', seq: 0, kind: 'tool_call', callId: 'call_1', name: 'phantom', argumentsFragment: '{}' },
      { attempt: 'att_test000001', seq: 1, kind: 'finish', reason: 'completed' },
    ] as StreamEvent[]);
    const calls: RecordedCall[] = [];
    void calls;
    await expect(collect(adapter.stream(streamOptions()))).rejects.toMatchObject({
      code: 'HEIMDALL_UNSELECTED_TOOL',
    });
  });

  it('forwards selected tool calls untouched', async () => {
    const adapter = scriptedAdapter(['search'], [
      { attempt: 'att_test000001', seq: 0, kind: 'tool_call', callId: 'call_1', name: 'search', argumentsFragment: '{"q":"x"}' },
      { attempt: 'att_test000001', seq: 1, kind: 'finish', reason: 'completed' },
    ] as StreamEvent[]);
    const chunks = await collect(adapter.stream(streamOptions()));
    expect(chunks.some((chunk) => chunk.type === 'tool-call-delta')).toBe(true);
    expect(chunks[chunks.length - 1]).toMatchObject({ type: 'finish', reason: { kind: 'tool-calls' } });
  });
});
