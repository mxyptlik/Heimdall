// Coordinator-input construction from real prepared decisions (FE026).
//
// Before FE026 the HTTP invocation path synthesised capability, tools, budget and
// policy for the coordinator. This module derives them from the catalog snapshot
// record the route actually selected and from the caller's effective policy, so
// the deployed process no longer invents ranking inputs. It is pure: the caller
// supplies the record, the policy and the request.
import {
  makeError,
  type CandidateProfile,
  type CapabilityResolution,
  type Money,
  type PolicyRule,
  type RouteRequest,
  type ToolDefinition,
} from '@heimdall/contracts';
import type { BudgetLedger } from '../domain/budget.js';
import type { RankedAttempt } from './coordinator.js';

export interface CoordinatorInputSources {
  readonly record: CandidateProfile;
  readonly policy: PolicyRule;
  readonly request: RouteRequest;
  readonly selectedToolIds: readonly string[];
  /** Ranked fallbacks from the route decision, in order; primary first. */
  readonly fallbackCandidateIds: readonly string[];
  readonly recordsById: ReadonlyMap<string, CandidateProfile>;
  /** Ledger snapshot for the caller's budget scope. */
  readonly ledger: BudgetLedger;
  /** Admission cost bound per candidate; undefined means unpriceable (skip). */
  readonly attemptCostBound: (candidateId: string) => Money | undefined;
  /** Candidate capability states derived from the record. */
  readonly revisionByCandidate?: ReadonlyMap<string, string>;
}

/** Build a capability resolution from a catalog record. Unknown stays unknown. */
export function capabilityFromRecord(record: CandidateProfile): CapabilityResolution {
  return {
    candidate: record.candidateId,
    revision: record.revision,
    modalities: record.modalities,
    tools: record.tools,
    capacity: record.capacity,
    policyVersion: 'runtime',
  } as CapabilityResolution;
}

/** The real model id a provider expects (resolved alias or documented id). */
export function modelIdFor(record: CandidateProfile): string {
  return record.model.model;
}

export function rankAttempts(sources: CoordinatorInputSources): RankedAttempt[] {
  const ordered: CandidateProfile[] = [];
  const primary = sources.record;
  ordered.push(primary);
  for (const id of sources.fallbackCandidateIds) {
    const found = sources.recordsById.get(id);
    if (found && found.candidateId !== primary.candidateId) ordered.push(found);
  }
  return ordered.map((record) => ({
    candidateId: record.candidateId,
    capability: capabilityFromRecord(record),
    model: modelIdFor(record),
  }));
}

/**
 * Response-format forwarding: the request's output schema is passed through to
 * the provider, never silently dropped, so a structured-output admission check
 * constrains actual generation.
 */
export function outputSchemaFor(request: RouteRequest): object | undefined {
  const schema = request.outputSchema as object | undefined;
  return schema === undefined || Object.keys(schema).length === 0 ? undefined : schema;
}

/**
 * Build the tool definitions the coordinator re-checks. Tool definitions come
 * from the request payload (the caller's own definitions), NOT from synthetic
 * placeholders: an id with no definition is an error rather than a fabricated
 * empty schema.
 */
export function toolDefinitionsFor(
  request: RouteRequest,
  selectedToolIds: readonly string[],
): { ok: true; tools: ToolDefinition[] } | { ok: false; error: ReturnType<typeof makeError> } {
  const catalog = request.toolSelection?.catalog ?? [];
  const byId = new Map(catalog.map((definition) => [definition.id, definition]));
  const tools: ToolDefinition[] = [];
  for (const id of selectedToolIds) {
    const definition = byId.get(id);
    if (!definition) {
      return {
        ok: false,
        error: makeError(
          'INVALID_REQUEST',
          `selected tool ${id} has no definition in the request catalog`,
        ),
      };
    }
    tools.push(definition);
  }
  return { ok: true, tools };
}

/**
 * Hard cap for admission: taken from the effective policy budget. A policy with
 * no hard cap yields undefined, and the caller must refuse strict-cap mode
 * rather than invent a cap.
 */
export function hardCapFor(policy: PolicyRule): Money | undefined {
  return policy.budgets?.hardCap;
}
