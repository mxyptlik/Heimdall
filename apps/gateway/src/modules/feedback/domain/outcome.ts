// Feedback domain (T033). Outcome events are caller-reported, deduplicated by
// event_key, tenant-isolated, and consent-aware. Missing outcomes are never
// counted as successes. Aggregates distinguish reported vs verified.

import { makeError, type HeimdallError } from '@heimdall/contracts';

export type OutcomeLabel =
  | 'tests_passed'
  | 'tests_failed'
  | 'typecheck_passed'
  | 'typecheck_failed'
  | 'lint_passed'
  | 'lint_failed'
  | 'patch_accepted'
  | 'patch_rejected'
  | 'completed'
  | 'failed'
  | 'corrected';

export interface OutcomeFeedback {
  readonly eventKey: string;
  readonly tenantId: string;
  readonly decisionId?: string;
  readonly attemptId?: string;
  readonly label: OutcomeLabel;
  readonly payload: Record<string, unknown>;
  readonly consent: boolean;
  readonly receivedAt?: string;
}

export function validateOutcome(
  input: unknown,
): { ok: true; value: OutcomeFeedback } | { ok: false; error: HeimdallError } {
  if (typeof input !== 'object' || input === null)
    return { ok: false, error: makeError('INVALID_REQUEST', 'outcome must be object') };
  const obj = input as Record<string, unknown>;
  const eventKey = obj['eventKey'];
  const tenantId = obj['tenantId'];
  const label = obj['label'];
  const payload = obj['payload'];
  const consent = obj['consent'];
  if (typeof eventKey !== 'string' || eventKey.length < 8 || eventKey.length > 128) {
    return { ok: false, error: makeError('INVALID_REQUEST', 'eventKey must be 8-128 chars') };
  }
  if (typeof tenantId !== 'string' || !tenantId.startsWith('ten_')) {
    return { ok: false, error: makeError('INVALID_REQUEST', 'tenantId must be ten_*') };
  }
  const allowed: OutcomeLabel[] = [
    'tests_passed',
    'tests_failed',
    'typecheck_passed',
    'typecheck_failed',
    'lint_passed',
    'lint_failed',
    'patch_accepted',
    'patch_rejected',
    'completed',
    'failed',
    'corrected',
  ];
  if (typeof label !== 'string' || !allowed.includes(label as OutcomeLabel)) {
    return { ok: false, error: makeError('INVALID_REQUEST', 'label must be known') };
  }
  if (typeof payload !== 'object' || payload === null) {
    return { ok: false, error: makeError('INVALID_REQUEST', 'payload must be object') };
  }
  if (typeof consent !== 'boolean' && consent !== undefined) {
    return { ok: false, error: makeError('INVALID_REQUEST', 'consent must be boolean') };
  }
  const feedback: OutcomeFeedback = {
    eventKey: eventKey as string,
    tenantId: tenantId as string,
    label: label as OutcomeLabel,
    payload: payload as Record<string, unknown>,
    consent: Boolean(consent),
    ...(typeof obj['decisionId'] === 'string' ? { decisionId: obj['decisionId'] as string } : {}),
    ...(typeof obj['attemptId'] === 'string' ? { attemptId: obj['attemptId'] as string } : {}),
  };
  return { ok: true, value: feedback };
}

export interface AggregateSummary {
  readonly version: string;
  readonly total: number;
  readonly succeeded: number;
  readonly failed: number;
  readonly missing: number;
  readonly consented: number;
  readonly byLabel: Record<string, number>;
  readonly reportedVsVerified: { reported: number; verified: number };
  readonly computedAt: string;
}
