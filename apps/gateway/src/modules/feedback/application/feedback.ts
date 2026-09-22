// Feedback application (T033). Deduplicates by event_key, preserves delayed
// outcomes, respects tenant isolation and consent. No auto-promotion.

import { makeError, type HeimdallError } from '@heimdall/contracts';
import { validateOutcome, type OutcomeFeedback } from '../domain/outcome.js';

export interface FeedbackStore {
  findByEventKey(eventKey: string): Promise<OutcomeFeedback | null>;
  insert(feedback: OutcomeFeedback): Promise<void>;
  listByTenant(tenantId: string): Promise<OutcomeFeedback[]>;
}

export type RecordResult =
  | { ok: true; value: OutcomeFeedback; isNew: boolean }
  | { ok: false; error: HeimdallError };

export async function recordOutcome(
  store: FeedbackStore,
  input: unknown,
  tenantId: string,
): Promise<RecordResult> {
  const validated = validateOutcome({ ...(input as Record<string, unknown>), tenantId });
  if (!validated.ok) return validated;
  const feedback = validated.value;

  const existing = await store.findByEventKey(feedback.eventKey);
  if (existing) {
    if (existing.tenantId !== tenantId) {
      return { ok: false, error: makeError('POLICY_DENIED', 'eventKey belongs to another tenant') };
    }
    // Deterministic: same payload is idempotent, different payload is conflict (not last-write-wins)
    const same =
      JSON.stringify(existing.payload) === JSON.stringify(feedback.payload) &&
      existing.label === feedback.label &&
      existing.consent === feedback.consent;
    if (same) return { ok: true, value: existing, isNew: false };
    return {
      ok: false,
      error: makeError('IDEMPOTENCY_CONFLICT', 'same eventKey with different payload'),
    };
  }

  await store.insert(feedback);
  return { ok: true, value: feedback, isNew: true };
}

export async function listOutcomes(
  store: FeedbackStore,
  tenantId: string,
): Promise<OutcomeFeedback[]> {
  return store.listByTenant(tenantId);
}
