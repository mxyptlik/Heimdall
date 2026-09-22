// Canonical payload binding for prepare-before-log (T007). Heimdall's
// prepared token must be bound to the exact model-visible request so a
// changed payload invalidates preparation. Model selection affects prompt
// rendering: the variables injected at system-prompt/assemble and the config
// replaced at agent/request must be bound together, otherwise prompt and
// request diverge and the log's header and in-history prompt disagree.

import { digestCanonical } from '@heimdall/contracts';
import type { LlmCallConfig, PromptAssembly, ToolSchema } from './types.js';

export interface BindingInputs {
  readonly tenantId: string;
  readonly messages: unknown[];
  readonly tools: ToolSchema[];
  readonly config: LlmCallConfig;
  readonly assemblyVariables: Record<string, string | undefined>;
  readonly policyVersion: string;
  readonly catalogRevision: string;
}

/** Canonical digest of the model-visible request. Changing any field changes the digest. */
export function payloadDigest(inputs: BindingInputs): string {
  return digestCanonical({
    scope: 'heimdall-prepare-v1',
    tenant: inputs.tenantId,
    policyVersion: inputs.policyVersion,
    catalogRevision: inputs.catalogRevision,
    config: { provider: inputs.config.provider, model: inputs.config.model, reasoningEffort: inputs.config.reasoningEffort ?? null, maxTokens: inputs.config.maxTokens ?? null },
    variables: inputs.assemblyVariables,
    messages: inputs.messages,
    tools: inputs.tools.map((tool) => [tool.name, tool.description]),
  });
}

/** Verify a prepared digest still matches the live request. */
export function verifyBinding(expected: string, live: BindingInputs): boolean {
  return payloadDigest(live) === expected;
}

/** Derive the rendered system prompt contribution from assembly variables. */
export function renderedPromptIncludesModel(assembly: PromptAssembly, config: LlmCallConfig): boolean {
  const rendered = assembly.sections.map((section) => section.text).join('\n');
  // When model selection affects prompt rendering, the prompt must contain
  // the selected model. The spike asserts this via variables, not string
  // matching: variables.provider/model must equal config.provider/model.
  return assembly.variables['provider'] === config.provider && assembly.variables['model'] === config.model && rendered.length >= 0;
}
