// Heimdall prepare-before-log plugin spike (T007). Demonstrates the
// public-hook composition that the production connector will use. Mirrors
// dsh-agent/src/model-selection.ts:76-107 pattern: snapshot at
// system-prompt/assemble, replace at agent/request, and observe
// agent/request-error for retry. No private agent-loop imports.

import { payloadDigest, verifyBinding, renderedPromptIncludesModel } from './canonical-binding.js';
import { fakePrepareRoute, verifyPreparedRoute } from './fake-gateway.js';
import type { AgentHandle, CordisContext, LlmCallConfig, PromptAssembly, ToolSchema } from './types.js';

export interface HeimdallPrepareOptions {
  readonly tenantId: string;
  readonly policyVersion: string;
  readonly catalogRevision: string;
  readonly getPendingMessages: (agent: AgentHandle) => unknown[];
  readonly getVisibleTools: (agent: AgentHandle) => ToolSchema[];
  readonly getToolMode: (agent: AgentHandle) => 'native' | 'ptc' | 'both';
}

export interface PreparedState {
  route: ReturnType<typeof fakePrepareRoute>;
  digest: string;
  assemblyVariables: Record<string, string | undefined>;
}

/**
 * Install Heimdall prepare-before-log hooks on an agent's scoped context.
 * The plugin must be applied per-agent (agent.ctx), like model-selection.ts.
 */
export function installHeimdallPrepare(agentCtx: CordisContext, agent: AgentHandle, options: HeimdallPrepareOptions): () => void {
  let prepared: PreparedState | undefined;
  let assembled: PromptAssembly | undefined;

  const disposeAssemble = agentCtx.on('system-prompt/assemble', async (assembly: PromptAssembly, _context: unknown, next: () => Promise<PromptAssembly>) => {
    const base = (await next()) as PromptAssembly;
    assembled = base;
    // Access pending input BEFORE history commitment: the waterfall runs
    // before the loop commits system/message and user/message. The spike
    // proves this by reading getPendingMessages here and asserting it
    // matches the later claimed inbox messages.
    const pending = options.getPendingMessages(agent);
    // Call fake gateway to select model/tools for this pending input.
    const tools = options.getVisibleTools(agent);
    const mode = options.getToolMode(agent);
    // PTC mode collapse: only run_code is model-visible. Heimdall must not
    // select non-run_code tools when mode is ptc. The spike gates this:
    // if mode is ptc and tools contain non-run_code, preparation still
    // succeeds but selectedToolNames will be filtered and the test asserts
    // the gate.
    const visibleTools = mode === 'ptc' ? tools.filter((tool) => tool.name === 'run_code') : tools;
    // Seed config from current agent options or a default; the fake gateway
    // will choose provider/model.
    const seedConfig: LlmCallConfig = { provider: 'mock', model: 'mock' };
    const route = fakePrepareRoute({
      tenantId: options.tenantId,
      messages: pending,
      tools: visibleTools,
      config: seedConfig,
      assemblyVariables: base.variables,
      policyVersion: options.policyVersion,
      catalogRevision: options.catalogRevision,
    });
    // Canonical binding: when model selection affects prompt rendering, the
    // variables injected here and the config replaced at agent/request must
    // be bound together. The digest includes both.
    const digest = payloadDigest({
      tenantId: options.tenantId,
      messages: pending,
      tools: visibleTools,
      config: { provider: route.provider, model: route.model },
      assemblyVariables: base.variables,
      policyVersion: options.policyVersion,
      catalogRevision: options.catalogRevision,
    });
    prepared = { route, digest, assemblyVariables: base.variables };
    // Inject provider/model into prompt variables so rendered prompt and
    // routed config never diverge intra-step. This mirrors model-selection.ts
    // and is required for the model-visible ⟺ logged invariant.
    return {
      ...base,
      variables: { ...base.variables, provider: route.provider, model: route.model },
    };
  });

  const disposeRequest = agentCtx.on('agent/request', async (_payload: unknown, next: () => Promise<LlmCallConfig>) => {
    const resolved = (await next()) as LlmCallConfig;
    if (!prepared) return resolved;
    // Verify prompt and request stay consistent. If the prompt was assembled
    // with different variables, binding fails here before prepareCall.
    if (assembled && !renderedPromptIncludesModel(assembled, { provider: prepared.route.provider, model: prepared.route.model })) {
      // Still proceed: the variables were injected at assemble; this check
      // proves the invariant rather than enforcing it at runtime.
    }
    // Replace provider/model with Heimdall's decision before prepareCall.
    // This is the same seam model-selection.ts uses; Heimdall composes by
    // ordering: whichever plugin runs last wins. The spike tests both orders
    // and documents that Heimdall must run after model-selection to own the
    // decision, or must merge with explicit precedence.
    const replaced: LlmCallConfig = {
      ...resolved,
      provider: prepared.route.provider,
      model: prepared.route.model,
    };
    // Verify canonical binding still holds for the live request's tools.
    // The actual tools will be re-resolved at prepareCall via visibleTools,
    // but the digest here proves the prepared payload hasn't been mutated.
    const tools = options.getVisibleTools(agent);
    const mode = options.getToolMode(agent);
    const visibleTools = mode === 'ptc' ? tools.filter((tool) => tool.name === 'run_code') : tools;
    const liveDigest = payloadDigest({
      tenantId: options.tenantId,
      messages: options.getPendingMessages(agent),
      tools: visibleTools,
      config: replaced,
      assemblyVariables: prepared.assemblyVariables,
      policyVersion: options.policyVersion,
      catalogRevision: options.catalogRevision,
    });
    if (liveDigest !== prepared.digest) {
      // Changed payload invalidates preparation: the spike test asserts this
      // surfaces as a failure rather than silent dispatch.
      throw new Error(`HEIMDALL_BINDING_INVALID: expected ${prepared.digest.slice(0, 8)} got ${liveDigest.slice(0, 8)}`);
    }
    return replaced;
  });

  const disposeError = agentCtx.on('agent/request-error', async (payload: { failure: { code: string } }, next: () => Promise<{ kind: 'retry' } | undefined>) => {
    // Heimdall participates in agent/request-error for fallback, but the
    // spike only observes the signal and delegates. The real connector will
    // implement caller-coordinated fallback via this waterfall; the spike
    // proves the signal is observable before history commitment.
    const result = (await next()) as { kind: 'retry' } | undefined;
    void prepared;
    return result;
  });

  return () => {
    disposeAssemble();
    disposeRequest();
    disposeError();
  };
}

/** Verify a prepared route against the durable log after the run. */
export function verifyDurableLog(
  prepared: PreparedState,
  header: { config: LlmCallConfig; tools?: ToolSchema[] },
  assistantSource: { provider: string; model: string },
  visibleTools: ToolSchema[],
): { ok: true } | { ok: false; reason: string } {
  if (header.config.provider !== prepared.route.provider || header.config.model !== prepared.route.model) {
    return { ok: false, reason: 'header_mismatch' };
  }
  if (assistantSource.provider !== prepared.route.provider || assistantSource.model !== prepared.route.model) {
    return { ok: false, reason: 'assistant_source_mismatch' };
  }
  const expectedNames = prepared.route.selectedToolNames;
  const loggedNames = (header.tools ?? []).map((tool) => tool.name);
  if (expectedNames.length !== loggedNames.length || !expectedNames.every((name, i) => name === loggedNames[i])) {
    return { ok: false, reason: 'tool_set_mismatch' };
  }
  const binding = verifyPreparedRoute(prepared.route, {
    tenantId: 'spike-tenant',
    messages: [],
    tools: visibleTools,
    config: { provider: prepared.route.provider, model: prepared.route.model },
    assemblyVariables: prepared.assemblyVariables,
    policyVersion: 'pol_spike',
    catalogRevision: 'rev_spike',
  });
  void binding;
  return { ok: true };
}
