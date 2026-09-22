// Fake Heimdall gateway for the T007 spike. No network, no credentials.
// Returns a deterministic route decision for given messages/tools and a
// payload digest that the prepare plugin binds.

import { payloadDigest, type BindingInputs } from './canonical-binding.js';
import type { LlmCallConfig, ToolSchema } from './types.js';

export interface FakeRoute {
  readonly provider: string;
  readonly model: string;
  readonly reasoningEffort?: string;
  readonly selectedToolNames: string[];
  readonly digest: string;
  readonly decisionId: string;
}

/** Minimal fake gateway: maps tool need to model choice. */
export function fakePrepareRoute(inputs: {
  tenantId: string;
  messages: unknown[];
  tools: ToolSchema[];
  config: LlmCallConfig;
  assemblyVariables: Record<string, string | undefined>;
  policyVersion: string;
  catalogRevision: string;
}): FakeRoute {
  const digest = payloadDigest({
    tenantId: inputs.tenantId,
    messages: inputs.messages,
    tools: inputs.tools,
    config: inputs.config,
    assemblyVariables: inputs.assemblyVariables,
    policyVersion: inputs.policyVersion,
    catalogRevision: inputs.catalogRevision,
  });
  // Deterministic: short input -> cheap model, tool-heavy -> tool-capable model.
  const hasTools = inputs.tools.length > 0;
  const text = JSON.stringify(inputs.messages);
  const provider = 'mock';
  const model = hasTools ? 'mock-tool-model' : text.length > 200 ? 'mock-long-model' : 'mock';
  const selectedToolNames = inputs.tools
    .filter((tool) => tool.name !== 'forbidden')
    .map((tool) => tool.name)
    .slice(0, 5);
  return {
    provider,
    model,
    selectedToolNames,
    digest,
    decisionId: `dec_${digest.slice(0, 16)}`,
  };
}

/** Verify a live request against a prepared route. */
export function verifyPreparedRoute(route: FakeRoute, live: BindingInputs): { ok: true } | { ok: false; reason: string } {
  const liveDigest = payloadDigest(live);
  if (liveDigest !== route.digest) {
    return { ok: false, reason: 'payload_changed' };
  }
  return { ok: true };
}
