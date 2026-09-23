// Selected-tool assembly for the DSH connector (T038). Narrows the
// model-visible tool set to exactly the Heimdall-selected definitions before
// the log freeze, without touching DSH execution validation.
//
// Mechanism (verified against ddefc45, no private imports): the agent loop
// builds the durable request from the waterfall-transformed assembly
// (dsh-agent-loop/src/agent.ts:369-380: toolsChanged/buildRequest read
// assembly.tools), and the system-prompt assembler treats the waterfall
// return as authoritative (dsh-system-prompt/src/index.ts:625-634). Filtering
// transformed.tools therefore determines the logged header tools.
//
// Deliberately NOT done via ctx.tools.restrict(): restrictions intersect
// monotonically (reselection would need disposer juggling), restrict() has no
// public scoped-names accessor (scope-owned names throw as unknown globals),
// it cannot name the reserved run_code transport, and empty allow-lists sit
// on an undocumented edge. Assembly filtering plus the adapter's emission
// guard (heimdall-adapter.ts) covers visibility and dispatch without those
// hazards; DSH execution validation (resolveExecution) is untouched.

import { dshLlmError } from './dsh-types.js';
import type { DshToolSchema } from './dsh-types.js';

export type ToolAssemblyMode = 'native' | 'ptc' | 'both';

export interface AssembledTools {
  /** Exactly the model-visible set: same object refs, DSH order preserved. */
  readonly selected: DshToolSchema[];
  /** Visible names Heimdall did not select. */
  readonly omitted: string[];
  /** Set when running under a non-native presentation (e2e PTC unproven). */
  readonly gate?: string;
}

/**
 * Narrow visible schemas to the Heimdall-selected ids. Every selected id must
 * name a visible tool; anything else is an invariant failure, never invented
 * or forwarded. Descriptions stay consistent with visibility by construction:
 * the same schema objects flow through.
 */
export function assembleSelectedTools(
  selectedIds: readonly string[],
  visible: readonly DshToolSchema[],
  mode: ToolAssemblyMode = 'native',
): AssembledTools {
  const byName = new Map(visible.map((tool) => [tool.name, tool]));
  for (const id of selectedIds) {
    if (!byName.has(id)) {
      throw dshLlmError(
        `Heimdall selected a tool outside the visible set: ${id}`,
        'INVARIANT',
      );
    }
  }
  const wanted = new Set(selectedIds);
  const selected = visible.filter((tool) => wanted.has(tool.name));
  const omitted = visible.filter((tool) => !wanted.has(tool.name)).map((tool) => tool.name);
  if (mode !== 'native') {
    // Mechanical filtering still applies, but end-to-end PTC presentation
    // (SDK renderers, run_code transport, sandbox execution) is unproven:
    // record the gate instead of claiming support.
    return { selected, omitted, gate: `ptc-presentation-gated:${mode}` };
  }
  return { selected, omitted };
}

/**
 * Check an emitted tool-call name against the selected set. Generated names
 * outside the selected set never reach DSH execution: fail loudly here.
 */
export function guardEmittedToolCall(
  name: string | undefined,
  selectedIds: readonly string[],
): void {
  if (name === undefined || name.length === 0) {
    throw dshLlmError('model emitted an unnamed tool call', 'INVARIANT');
  }
  if (!selectedIds.includes(name)) {
    throw dshLlmError(
      `model emitted an unselected tool call: ${name} (selected: ${selectedIds.join(', ') || '(none)'})`,
      'HEIMDALL_UNSELECTED_TOOL',
    );
  }
}
