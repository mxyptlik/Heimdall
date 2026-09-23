// T040a live-boot wiring tests. The global install resolves agents per event
// (loader boots share one plugin across agents) instead of closing over one.
// Keyless: fake gateway behind SDK fetch, fake DSH host with waterfall
// semantics and live-shaped payloads (agent in payload/context).

import { describe, expect, it } from 'vitest';
import type { RouteResult } from '@heimdall/contracts';
import { HeimdallClient } from '@heimdall/sdk';
import { apply as applyLive } from './live.js';
import {
  RoutingStateStore,
  defaultSessionKey,
  installHeimdallGlobal,
  type GlobalRoutingDeps,
  type LiveAgent,
} from './routing.js';
import { RecoveryTracker } from './recovery.js';
import type { PreparedDecision } from './heimdall-adapter.js';
import type { DshHostContext, DshLlmAdapter } from './dsh-types.js';

const PRIMARY = 'cand_test00000001';
const FALLBACK = 'cand_test00000002';

function routeResultFixture(): RouteResult {
  return {
    decisionId: 'dec_test00000001',
    candidateId: PRIMARY,
    candidateRevision: 'rev_test00000001',
    selectedToolIds: ['search'],
    rankedFallbacks: [FALLBACK],
    reasonCodes: ['model_selected'],
    dependencyVersions: { policy: 'pol_test000001', catalog: 'rev_test000001' },
    routingState: {
      stateVersion: 'v1',
      priorCandidate: PRIMARY,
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
      return new Response(JSON.stringify(routeResultFixture()), { status: 200 });
    }
    if (url.endsWith('/v1/models')) {
      return new Response(JSON.stringify({ tenant: 't', revision: 'r', records: [] }), { status: 200 });
    }
    return new Response('not found', { status: 404 });
  }) as typeof globalThis.fetch;
}

class FakeHost implements DshHostContext {
  readonly handlers = new Map<string, ((...args: any[]) => unknown)[]>();
  readonly registered: { providers: string[]; adapter: DshLlmAdapter }[] = [];
  readonly llm = {
    registerAdapter: (providers: string[], adapter: DshLlmAdapter): (() => void) => {
      this.registered.push({ providers, adapter });
      return () => {};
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

function liveAgent(overrides: Partial<LiveAgent> = {}): LiveAgent {
  return { id: 'agent-1', session: { id: 'sess-1' }, ...overrides };
}

function textBatch(text: string): { role: string; content: { type: string; text: string }[] }[] {
  return [{ role: 'user', content: [{ type: 'text', text }] }];
}

function assemblyFixture(
  tools: unknown[] = [{ name: 'search', description: 'Search', parameters: { type: 'object' } }],
) {
  return { variables: {}, sections: [], contexts: [], tools };
}

function wiring(calls: RecordedCall[]): { deps: GlobalRoutingDeps; tracker: RecoveryTracker } {
  const client = new HeimdallClient({
    baseUrl: 'http://heimdall.test',
    apiKey: 'test-key',
    fetch: fakeGateway(calls),
  });
  const tracker = new RecoveryTracker();
  const deps: GlobalRoutingDeps = {
    client,
    applicationProfile: 'coding-agent',
    policyRef: 'pol_test000001',
    providerRoute: 'heimdall',
    store: new RoutingStateStore(),
    decisions: new Map<string, PreparedDecision>(),
    recovery: tracker,
    toolMode: 'native',
  };
  return { deps, tracker };
}

async function claim(host: FakeHost, agent: LiveAgent, messages: unknown[]): Promise<void> {
  for (const message of messages) {
    await host.handler('agent/inbox/claimed')({ agent, message, turn: 1 });
  }
}

describe('global live install', () => {
  it('registers the claim capture plus the three routing seams', () => {
    const host = new FakeHost();
    const dispose = installHeimdallGlobal(host, wiring([]).deps);
    expect([...host.handlers.keys()].sort()).toEqual([
      'agent/inbox/claimed',
      'agent/request',
      'agent/request-error',
      'system-prompt/assemble',
    ]);
    dispose();
  });

  it('prepares from the claimed inbox batch and names the candidate', async () => {
    const calls: RecordedCall[] = [];
    const { deps } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallGlobal(host, deps);
    const agent = liveAgent();

    await claim(host, agent, textBatch('fix the login bug'));
    const assembly = assemblyFixture([{ name: 'search', description: 'Search', parameters: { type: 'object' } }]);
    const assembled = (await host.handler('system-prompt/assemble')(
      assembly,
      { agent },
      async () => assembly,
    )) as typeof assembly;
    expect(assembled.variables).toMatchObject({ provider: 'heimdall', model: PRIMARY });
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(1);

    const config = (await host.handler('agent/request')(
      { agent, turn: 1, step: 1, signal: new AbortController().signal },
      async () => ({ provider: 'heimdall', model: 'stale' }),
    )) as { provider: string; model: string };
    expect(config).toMatchObject({ provider: 'heimdall', model: PRIMARY });
    dispose();
  });

  it('passes agent-less assemblies through without preparing', async () => {
    const calls: RecordedCall[] = [];
    const { deps } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallGlobal(host, deps);
    const assembly = assemblyFixture();
    const out = await host.handler('system-prompt/assemble')(assembly, {}, async () => assembly);
    expect(out).toBe(assembly);
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(0);
    dispose();
  });

  it('passes assemblies without a captured batch through instead of misrouting', async () => {
    const calls: RecordedCall[] = [];
    const { deps } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallGlobal(host, deps);
    // No claim ran for this agent (auxiliary flow): never invent input.
    const assembly = assemblyFixture();
    const out = await host.handler('system-prompt/assemble')(
      assembly,
      { agent: liveAgent() },
      async () => assembly,
    );
    expect(out).toBe(assembly);
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(0);
    dispose();
  });

  it('consumes each captured batch once', async () => {
    const calls: RecordedCall[] = [];
    const { deps } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallGlobal(host, deps);
    const agent = liveAgent();
    await claim(host, agent, textBatch('first'));
    const assembly = assemblyFixture();
    await host.handler('system-prompt/assemble')(assembly, { agent }, async () => assembly);
    // No new claim: the second assembly must not reuse the consumed batch.
    const out = await host.handler('system-prompt/assemble')(assembly, { agent }, async () => assembly);
    expect(out).toBe(assembly);
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(1);
    dispose();
  });

  it('keeps per-session batches separate across agents', async () => {
    const calls: RecordedCall[] = [];
    const { deps } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallGlobal(host, deps);
    const first = liveAgent({ id: 'agent-1', session: { id: 'sess-1' } });
    const second = liveAgent({ id: 'agent-2', session: { id: 'sess-2' } });
    await claim(host, first, textBatch('task one'));
    await claim(host, second, textBatch('task two'));
    const assembly = assemblyFixture();
    await host.handler('system-prompt/assemble')(assembly, { agent: second }, async () => assembly);
    await host.handler('system-prompt/assemble')(assembly, { agent: first }, async () => assembly);
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(2);
    const bodies = calls
      .filter((call) => call.url.endsWith('/v1/routes'))
      .map((call) => JSON.stringify(call.body));
    expect(bodies[0]).toContain('task two');
    expect(bodies[1]).toContain('task one');
    dispose();
  });

  it('respects an explicit non-Heimdall pin from live options', async () => {
    const calls: RecordedCall[] = [];
    const { deps } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallGlobal(host, deps);
    const agent = liveAgent({ options: { provider: 'other', model: 'other-model' } });
    await claim(host, agent, textBatch('pinned work'));
    const assembly = assemblyFixture();
    const out = await host.handler('system-prompt/assemble')(assembly, { agent }, async () => assembly);
    expect(out).toBe(assembly);
    expect(calls.filter((call) => call.url.endsWith('/v1/routes'))).toHaveLength(0);
    dispose();
  });

  it('never hijacks a resolved non-Heimdall provider at request time', async () => {
    const calls: RecordedCall[] = [];
    const { deps } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallGlobal(host, deps);
    const agent = liveAgent();
    await claim(host, agent, textBatch('work'));
    const assembly = assemblyFixture();
    await host.handler('system-prompt/assemble')(assembly, { agent }, async () => assembly);
    expect(deps.decisions.get('sess-1')?.candidateId).toBe(PRIMARY);
    // The loop resolved another route after assembly: the pin wins.
    const config = (await host.handler('agent/request')(
      { agent, turn: 1, step: 1, signal: new AbortController().signal },
      async () => ({ provider: 'other', model: 'other-model' }),
    )) as { provider: string; model: string };
    expect(config).toEqual({ provider: 'other', model: 'other-model' });
    dispose();
  });

  it('recovers through the fallback keyed by the payload agent', async () => {
    const calls: RecordedCall[] = [];
    const { deps, tracker } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallGlobal(host, deps);
    const agent = liveAgent();
    await claim(host, agent, textBatch('work'));
    const assembly = assemblyFixture();
    await host.handler('system-prompt/assemble')(assembly, { agent }, async () => assembly);

    let delegated = false;
    const action = (await host.handler('agent/request-error')(
      {
        agent,
        failure: { code: 'PROVIDER_UNAVAILABLE', message: 'down' },
        turn: 1,
        step: 1,
        provider: 'heimdall',
        signal: new AbortController().signal,
      },
      async () => {
        delegated = true;
        return undefined;
      },
    )) as { kind: 'retry' } | undefined;
    expect(action).toEqual({ kind: 'retry' });
    expect(delegated).toBe(false);
    expect(deps.decisions.get('sess-1')?.candidateId).toBe(FALLBACK);
    expect(tracker.attemptLog('sess-1')).toHaveLength(1);
    dispose();
  });

  it('maps prior tool results from follow-up batches', async () => {
    const calls: RecordedCall[] = [];
    const { deps } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallGlobal(host, deps);
    const agent = liveAgent();
    await claim(host, agent, [
      {
        role: 'user',
        content: [{ type: 'tool-result', toolCallId: 'call_1', content: [{ type: 'text', text: 'found it' }] }],
      },
    ]);
    const assembly = assemblyFixture();
    const assembled = (await host.handler('system-prompt/assemble')(
      assembly,
      { agent },
      async () => assembly,
    )) as typeof assembly;
    expect(assembled.variables).toMatchObject({ provider: 'heimdall', model: PRIMARY });
    const routeBody = calls.find((call) => call.url.endsWith('/v1/routes'))?.body as {
      messages?: { role?: string; toolCallId?: string }[];
    };
    expect(routeBody.messages).toMatchObject([{ role: 'tool', toolCallId: 'call_1' }]);
    dispose();
  });

  it('fails loudly on unroutable blocks instead of dropping them', async () => {
    const calls: RecordedCall[] = [];
    const { deps } = wiring(calls);
    const host = new FakeHost();
    const dispose = installHeimdallGlobal(host, deps);
    const agent = liveAgent();
    await claim(host, agent, [{ role: 'user', content: [{ type: 'image', image: 'bytes' }] }]);
    const assembly = assemblyFixture();
    await expect(
      host.handler('system-prompt/assemble')(assembly, { agent }, async () => assembly),
    ).rejects.toMatchObject({ code: 'UNSUPPORTED_OPTION' });
    dispose();
  });
});

describe('live session keys', () => {
  it('prefers the live session id and falls back to the agent id', () => {
    expect(defaultSessionKey({ id: 'agent-1', session: { id: 'sess-9' } })).toBe('sess-9');
    expect(defaultSessionKey({ id: 'agent-1' })).toBe('agent-1');
    expect(defaultSessionKey({ id: 'agent-1', session: {} })).toBe('agent-1');
  });
});

describe('live plugin apply', () => {
  it('validates config and registers the heimdall route', () => {
    const host = new FakeHost();
    expect(() =>
      applyLive(host, { baseUrl: 'notaurl', apiKey: 'k', policyRef: 'p' } as never),
    ).toThrow();
    const dispose = applyLive(host, {
      baseUrl: 'http://heimdall.test',
      apiKey: 'test-key',
      policyRef: 'pol_test000001',
      fetch: fakeGateway([]),
    });
    expect(host.registered).toHaveLength(1);
    expect(host.registered[0]?.providers).toEqual(['heimdall']);
    expect([...host.handlers.keys()].sort()).toEqual([
      'agent/inbox/claimed',
      'agent/request',
      'agent/request-error',
      'system-prompt/assemble',
    ]);
    expect(typeof dispose).toBe('function');
    dispose();
  });

  it('rejects unknown tool modes instead of guessing', () => {
    expect(() =>
      applyLive(new FakeHost(), {
        baseUrl: 'http://heimdall.test',
        apiKey: 'test-key',
        policyRef: 'pol_test000001',
        toolMode: 'carrier-pigeon',
      } as never),
    ).toThrow();
  });
});
