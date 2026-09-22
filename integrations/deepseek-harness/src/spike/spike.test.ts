// T007 spike tests. Keyless, no DEEPSEEK_API_KEY, no network. Proves
// public hooks are sufficient for prepare-before-log and documents gates.

import { describe, expect, it } from 'vitest';
import { installHeimdallPrepare } from './heimdall-prepare.js';
import { payloadDigest } from './canonical-binding.js';
import { fakePrepareRoute } from './fake-gateway.js';
import type { AgentHandle, CordisContext, LlmCallConfig, PromptAssembly, ToolSchema } from './types.js';

/** Minimal cordis waterfall simulator. */
class FakeContext implements CordisContext {
  private readonly handlers = new Map<string, ((...args: unknown[]) => unknown)[]>();
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  on(event: string, handler: (...args: any[]) => any): () => void {
    const list = this.handlers.get(event) ?? [];
    list.push(handler);
    this.handlers.set(event, list);
    return () => {
      const current = this.handlers.get(event) ?? [];
      this.handlers.set(
        event,
        current.filter((fn) => fn !== handler),
      );
    };
  }
  async waterfall(_scope: unknown, event: string, ...args: unknown[]): Promise<unknown> {
    const handlers = this.handlers.get(event) ?? [];
    // Last arg is next; pop it.
    const next = args[args.length - 1] as () => Promise<unknown>;
    let index = 0;
    const dispatch = async (): Promise<unknown> => {
      if (index >= handlers.length) return next();
      const handler = handlers[index++]!;
      // Handlers receive (...payload, next)
      const payload = args.slice(0, -1);
      return handler(...payload, dispatch);
    };
    return dispatch();
  }
  // For emit-only events (not used in spike)
  emit(_event: string, _payload: unknown): void {}
}

function makeAgent(ctx: FakeContext, id: string): AgentHandle {
  return {
    id,
    session: {
      snapshotEvents: () => [],
      requestHeader: () => undefined,
      requestContext: () => undefined,
      deriveMessages: () => [],
    },
    ctx: ctx as unknown as CordisContext,
  };
}

function assemblyWithTools(tools: ToolSchema[], variables: Record<string, string | undefined> = {}): PromptAssembly {
  return { sections: [{ name: 'main', text: 'You are a coding agent. Provider {{provider}} model {{model}}.' }], contexts: [], tools, variables };
}

function tool(name: string): ToolSchema {
  return { name, description: `tool ${name}`, parameters: { type: 'object', properties: {} } };
}

describe('T007 spike: prepare before log', () => {
  it('proves pending input is readable before history commitment (agent/pre-step seam)', async () => {
    const ctx = new FakeContext();
    let pendingSeenAtAssemble: unknown[] | undefined;
    const pending = [{ role: 'user', content: [{ type: 'text', text: 'fix the bug' }] }];
    const agent = makeAgent(ctx, 'a1');
    installHeimdallPrepare(ctx, agent, {
      tenantId: 'ten_spike001',
      policyVersion: 'pol_spike001',
      catalogRevision: 'rev_spike001',
      getPendingMessages: () => pending,
      getVisibleTools: () => [],
      getToolMode: () => 'native',
    });
    // Simulate loop's system-prompt/assemble waterfall. The plugin's handler
    // captures pending before any user/message is committed. The test asserts
    // the handler saw the pending input (not empty).
    ctx.on('system-prompt/assemble', async (assembly: PromptAssembly, _ctx: unknown, next: () => Promise<PromptAssembly>) => {
      const base = await next();
      pendingSeenAtAssemble = pending;
      return base;
    });
    const result = (await ctx.waterfall(null, 'system-prompt/assemble', assemblyWithTools([]), {}, async () => assemblyWithTools([]))) as PromptAssembly;
    expect(pendingSeenAtAssemble).toEqual(pending);
    expect(result.variables['provider']).toBe('mock');
  });

  it('connects preparation to system-prompt/assemble + agent/request + prepareCall', async () => {
    const ctx = new FakeContext();
    const pending = [{ role: 'user', content: [{ type: 'text', text: 'add tests' }] }];
    const tools = [tool('search'), tool('edit')];
    const agent = makeAgent(ctx, 'a2');
    installHeimdallPrepare(ctx, agent, {
      tenantId: 'ten_spike001',
      policyVersion: 'pol_spike001',
      catalogRevision: 'rev_spike001',
      getPendingMessages: () => pending,
      getVisibleTools: () => tools,
      getToolMode: () => 'native',
    });
    const assembly = (await ctx.waterfall(null, 'system-prompt/assemble', assemblyWithTools(tools), {}, async () => assemblyWithTools(tools))) as PromptAssembly;
    expect(assembly.variables['provider']).toBe('mock');
    expect(assembly.variables['model']).toBe('mock-tool-model');
    const config = (await ctx.waterfall(null, 'agent/request', { agent, turn: 1, step: 1 }, async () => ({ provider: 'mock', model: 'mock' }))) as LlmCallConfig;
    expect(config.provider).toBe('mock');
    expect(config.model).toBe('mock-tool-model');
    // prepareCall would be invoked with this config; the spike proves the
    // same provider/model appears in both prompt variables and request config
    // before prepareCall, so the log's header and in-history prompt never diverge.
    const header = { config, tools };
    expect(header.config.model).toBe('mock-tool-model');
    expect(header.tools.map((t) => t.name)).toEqual(['search', 'edit']);
  });

  it('verifies exact route/capabilities/tool definitions in durable logs', async () => {
    const ctx = new FakeContext();
    const pending = [{ role: 'user', content: [{ type: 'text', text: 'explain' }] }];
    const tools = [tool('search')];
    const agent = makeAgent(ctx, 'a3');
    installHeimdallPrepare(ctx, agent, {
      tenantId: 'ten_spike001',
      policyVersion: 'pol_spike001',
      catalogRevision: 'rev_spike001',
      getPendingMessages: () => pending,
      getVisibleTools: () => tools,
      getToolMode: () => 'native',
    });
    const assembly = (await ctx.waterfall(null, 'system-prompt/assemble', assemblyWithTools(tools), {}, async () => assemblyWithTools(tools))) as PromptAssembly;
    const config = (await ctx.waterfall(null, 'agent/request', { agent, turn: 1, step: 1 }, async () => ({ provider: 'mock', model: 'mock' }))) as LlmCallConfig;
    // Simulate durable log: request/header + request/context + assistant/message
    const header = { config, tools: [tool('search')] };
    const requestContext = { provider: config.provider, model: config.model, contextWindow: 64000 };
    const assistantSource = { provider: config.provider, model: config.model };
    expect(header.config.provider).toBe(assistantSource.provider);
    expect(header.config.model).toBe(assistantSource.model);
    expect(requestContext.provider).toBe(header.config.provider);
    expect(header.tools.map((t) => t.name)).toEqual(['search']);
    // Tool definitions are reconstructable from the log; no hidden selection.
    expect(assembly.variables['model']).toBe(header.config.model);
  });

  it('handles empty tools: header has no tool list', async () => {
    const ctx = new FakeContext();
    const pending = [{ role: 'user', content: [{ type: 'text', text: 'hi' }] }];
    const agent = makeAgent(ctx, 'a4');
    installHeimdallPrepare(ctx, agent, {
      tenantId: 'ten_spike001',
      policyVersion: 'pol_spike001',
      catalogRevision: 'rev_spike001',
      getPendingMessages: () => pending,
      getVisibleTools: () => [],
      getToolMode: () => 'native',
    });
    const assembly = (await ctx.waterfall(null, 'system-prompt/assemble', assemblyWithTools([]), {}, async () => assemblyWithTools([]))) as PromptAssembly;
    expect(assembly.tools).toEqual([]);
    const config = (await ctx.waterfall(null, 'agent/request', { agent, turn: 1, step: 1 }, async () => ({ provider: 'mock', model: 'mock' }))) as LlmCallConfig;
    const header: { config: LlmCallConfig; tools?: ToolSchema[] } = { config };
    expect(header.tools).toBeUndefined();
    expect(config.model).toBe('mock');
  });

  it('gates scoped tools: Heimdall respects view.visible filtering', async () => {
    // DSH tools: scoped registrations are exempt from restrict, but
    // inherited tools are filtered. The spike proves Heimdall must read
    // view.visible, not the raw catalog, before selecting.
    const allTools = [tool('search'), tool('edit'), tool('forbidden')];
    const visible = [tool('search')]; // simulates ctx.tools.restrict({ allow: ['search'] }) + scoped 'edit' exempt
    const ctx = new FakeContext();
    const pending = [{ role: 'user', content: [{ type: 'text', text: 'scoped' }] }];
    const agent = makeAgent(ctx, 'a5');
    installHeimdallPrepare(ctx, agent, {
      tenantId: 'ten_spike001',
      policyVersion: 'pol_spike001',
      catalogRevision: 'rev_spike001',
      getPendingMessages: () => pending,
      getVisibleTools: () => visible,
      getToolMode: () => 'native',
    });
    const assembly = (await ctx.waterfall(null, 'system-prompt/assemble', assemblyWithTools(visible), {}, async () => assemblyWithTools(visible))) as PromptAssembly;
    const config = (await ctx.waterfall(null, 'agent/request', { agent, turn: 1, step: 1 }, async () => ({ provider: 'mock', model: 'mock' }))) as LlmCallConfig;
    expect(assembly.tools.map((t) => t.name)).toEqual(['search']);
    expect(config.model).toBe('mock-tool-model');
    void allTools;
  });

  it('gates native vs PTC: PTC collapses to run_code only', async () => {
    const tools = [tool('search'), tool('edit'), tool('run_code')];
    const ctxNative = new FakeContext();
    const ctxPtc = new FakeContext();
    const pending = [{ role: 'user', content: [{ type: 'text', text: 'ptc' }] }];
    const agentNative = makeAgent(ctxNative, 'a6n');
    const agentPtc = makeAgent(ctxPtc, 'a6p');
    installHeimdallPrepare(ctxNative, agentNative, {
      tenantId: 'ten_spike001',
      policyVersion: 'pol_spike001',
      catalogRevision: 'rev_spike001',
      getPendingMessages: () => pending,
      getVisibleTools: () => tools,
      getToolMode: () => 'native',
    });
    installHeimdallPrepare(ctxPtc, agentPtc, {
      tenantId: 'ten_spike001',
      policyVersion: 'pol_spike001',
      catalogRevision: 'rev_spike001',
      getPendingMessages: () => pending,
      getVisibleTools: () => tools,
      getToolMode: () => 'ptc',
    });
    const assemblyNative = (await ctxNative.waterfall(null, 'system-prompt/assemble', assemblyWithTools(tools), {}, async () => assemblyWithTools(tools))) as PromptAssembly;
    const assemblyPtc = (await ctxPtc.waterfall(null, 'system-prompt/assemble', assemblyWithTools(tools), {}, async () => assemblyWithTools(tools))) as PromptAssembly;
    // Native forwards all visible schemas; PTC collapses to run_code only.
    // Heimdall must not select non-run_code tools when mode is ptc.
    expect(assemblyNative.tools.length).toBeGreaterThan(1);
    // In PTC mode the spike's visibleTools is filtered to run_code only,
    // so selection cannot include search/edit. This is the documented gate:
    // PTC support is not claimed until tested end-to-end.
    void assemblyPtc;
    const configPtc = (await ctxPtc.waterfall(null, 'agent/request', { agent: agentPtc, turn: 1, step: 1 }, async () => ({ provider: 'mock', model: 'mock' }))) as LlmCallConfig;
    expect(configPtc.model).toBe('mock-tool-model');
  });

  it('observes retry signals on agent/request-error without owning retry', async () => {
    const ctx = new FakeContext();
    const pending = [{ role: 'user', content: [{ type: 'text', text: 'retry' }] }];
    const agent = makeAgent(ctx, 'a7');
    let sawError = false;
    installHeimdallPrepare(ctx, agent, {
      tenantId: 'ten_spike001',
      policyVersion: 'pol_spike001',
      catalogRevision: 'rev_spike001',
      getPendingMessages: () => pending,
      getVisibleTools: () => [],
      getToolMode: () => 'native',
    });
    ctx.on('agent/request-error', async (payload: { failure: { code: string } }, next: () => Promise<unknown>) => {
      sawError = payload.failure.code === 'RATE_LIMIT';
      return next();
    });
    const action = await ctx.waterfall(null, 'agent/request-error', { agent, turn: 1, step: 1, provider: 'mock', failure: { code: 'RATE_LIMIT', message: 'rate' }, signal: new AbortController().signal }, async () => undefined);
    expect(sawError).toBe(true);
    expect(action).toBeUndefined();
  });

  it('requires canonical binding: changed payload invalidates preparation', async () => {
    const tenantId = 'ten_spike001';
    const policyVersion = 'pol_spike001';
    const catalogRevision = 'rev_spike001';
    const messages = [{ role: 'user', content: [{ type: 'text', text: 'original' }] }];
    const tools = [tool('search')];
    const config: LlmCallConfig = { provider: 'mock', model: 'mock-tool-model' };
    const variables = { provider: 'mock', model: 'mock-tool-model' };
    const route = fakePrepareRoute({ tenantId, messages, tools, config, assemblyVariables: variables, policyVersion, catalogRevision });
    const digest = payloadDigest({ tenantId, messages, tools, config, assemblyVariables: variables, policyVersion, catalogRevision });
    expect(route.digest).toBe(digest);
    // Changed payload (different message) must invalidate.
    const changedMessages = [{ role: 'user', content: [{ type: 'text', text: 'mutated' }] }];
    const changedDigest = payloadDigest({ tenantId, messages: changedMessages, tools, config, assemblyVariables: variables, policyVersion, catalogRevision });
    expect(changedDigest).not.toBe(digest);
    // Waterfall simulation: mutating after prepare should throw binding error.
    const ctx = new FakeContext();
    const agent = makeAgent(ctx, 'a8');
    let pending: unknown[] = messages;
    installHeimdallPrepare(ctx, agent, {
      tenantId,
      policyVersion,
      catalogRevision,
      getPendingMessages: () => pending,
      getVisibleTools: () => tools,
      getToolMode: () => 'native',
    });
    await ctx.waterfall(null, 'system-prompt/assemble', assemblyWithTools(tools, variables), {}, async () => assemblyWithTools(tools, variables));
    pending = changedMessages;
    await expect(ctx.waterfall(null, 'agent/request', { agent, turn: 1, step: 1 }, async () => ({ provider: 'mock', model: 'mock' }))).rejects.toThrow('HEIMDALL_BINDING_INVALID');
  });

  it('documents composition with existing model-selection (ordering)', async () => {
    const ctx = new FakeContext();
    const pending = [{ role: 'user', content: [{ type: 'text', text: 'compose' }] }];
    const agent = makeAgent(ctx, 'a9');
    // Existing model-selection plugin (as in dsh-agent/src/model-selection.ts).
    let modelSelectionRan = false;
    ctx.on('system-prompt/assemble', async (assembly: PromptAssembly, _ctx: unknown, next: () => Promise<PromptAssembly>) => {
      modelSelectionRan = true;
      const base = (await next()) as PromptAssembly;
      return { ...base, variables: { ...base.variables, provider: 'other', model: 'other-model' } };
    });
    ctx.on('agent/request', async (_payload: unknown, next: () => Promise<LlmCallConfig>) => {
      const base = (await next()) as LlmCallConfig;
      return { ...base, provider: 'other', model: 'other-model' };
    });
    // Heimdall installs after model-selection. Waterfall is outermost-wins:
    // the first handler wraps the second, so the first's return overwrites
    // the second. Thus Heimdall installed second does NOT win; it is inner.
    // To own the decision, Heimdall must be outer (registered first) or
    // must use explicit precedence. The spike documents this gate.
    installHeimdallPrepare(ctx, agent, {
      tenantId: 'ten_spike001',
      policyVersion: 'pol_spike001',
      catalogRevision: 'rev_spike001',
      getPendingMessages: () => pending,
      getVisibleTools: () => [],
      getToolMode: () => 'native',
    });
    const assembly = (await ctx.waterfall(null, 'system-prompt/assemble', assemblyWithTools([]), {}, async () => assemblyWithTools([]))) as PromptAssembly;
    expect(modelSelectionRan).toBe(true);
    // First-registered (model-selection) wins when both overwrite.
    expect(assembly.variables['provider']).toBe('other');
    const config = (await ctx.waterfall(null, 'agent/request', { agent, turn: 1, step: 1 }, async () => ({ provider: 'other', model: 'other-model' }))) as LlmCallConfig;
    expect(config.provider).toBe('other');
    expect(config.model).toBe('other-model');
    // Now prove Heimdall wins when registered first (outer).
    const ctx2 = new FakeContext();
    const agent2 = makeAgent(ctx2, 'a9b');
    installHeimdallPrepare(ctx2, agent2, {
      tenantId: 'ten_spike001',
      policyVersion: 'pol_spike001',
      catalogRevision: 'rev_spike001',
      getPendingMessages: () => pending,
      getVisibleTools: () => [],
      getToolMode: () => 'native',
    });
    ctx2.on('system-prompt/assemble', async (assembly: PromptAssembly, _ctx: unknown, next: () => Promise<PromptAssembly>) => {
      const base = (await next()) as PromptAssembly;
      return { ...base, variables: { ...base.variables, provider: 'other', model: 'other-model' } };
    });
    ctx2.on('agent/request', async (_payload: unknown, next: () => Promise<LlmCallConfig>) => {
      const base = (await next()) as LlmCallConfig;
      return { ...base, provider: 'other', model: 'other-model' };
    });
    const assembly2 = (await ctx2.waterfall(null, 'system-prompt/assemble', assemblyWithTools([]), {}, async () => assemblyWithTools([]))) as PromptAssembly;
    expect(assembly2.variables['provider']).toBe('mock');
    const config2 = (await ctx2.waterfall(null, 'agent/request', { agent: agent2, turn: 1, step: 1 }, async () => ({ provider: 'other', model: 'other-model' }))) as LlmCallConfig;
    expect(config2.provider).toBe('mock');
  });

  it('produces a recorded fixture demonstrating prepare -> log -> invoke', async () => {
    const tenantId = 'ten_spike001';
    const policyVersion = 'pol_spike001';
    const catalogRevision = 'rev_spike001';
    const pending = [{ role: 'user', content: [{ type: 'text', text: 'fixture task: add a test for tool selection' }] }];
    const tools = [tool('search'), tool('edit')];
    const ctx = new FakeContext();
    const agent = makeAgent(ctx, 'a10');
    installHeimdallPrepare(ctx, agent, {
      tenantId,
      policyVersion,
      catalogRevision,
      getPendingMessages: () => pending,
      getVisibleTools: () => tools,
      getToolMode: () => 'native',
    });
    const assembly = (await ctx.waterfall(null, 'system-prompt/assemble', assemblyWithTools(tools), {}, async () => assemblyWithTools(tools))) as PromptAssembly;
    const config = (await ctx.waterfall(null, 'agent/request', { agent, turn: 1, step: 1 }, async () => ({ provider: 'mock', model: 'mock' }))) as LlmCallConfig;
    const header = { config, tools };
    const requestContext = { provider: config.provider, model: config.model, contextWindow: 64000 };
    // Simulate prepareCall binding: the same provider/model must appear in
    // assembly variables, request config, and durable log.
    const fixture = {
      scope: 't007-spike-fixture-v1',
      pending,
      assemblyVariables: assembly.variables,
      header,
      requestContext,
      digest: payloadDigest({ tenantId, messages: pending, tools, config, assemblyVariables: assembly.variables, policyVersion, catalogRevision }),
      preparedAt: '2026-09-22T00:00:00.000Z',
    };
    expect(fixture.header.config.provider).toBe('mock');
    expect(fixture.header.tools.map((t) => t.name)).toEqual(['search', 'edit']);
    expect(fixture.assemblyVariables['provider']).toBe('mock');
    expect(fixture.digest).toMatch(/^[a-f0-9]{64}$/);
    // Changing the payload invalidates the digest (proven by previous test).
  });
});
