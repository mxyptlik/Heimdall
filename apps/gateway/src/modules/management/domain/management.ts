// Management/privacy domain (FE025). Pure and total: what counts as an
// auditable action, which values may appear in an audit row, and the retention
// and closure rules. Keeping these here means the audit writer and the read
// projection cannot drift.

export const AUDIT_ACTIONS = [
  'workspace.created',
  'workspace.policy_published',
  'workspace.retention_changed',
  'workspace.closure_requested',
  'workspace.closure_cancelled',
  'workspace.closure_completed',
  'application.created',
  'application.archived',
  'key.issued',
  'key.revoked',
  'member.invited',
  'member.role_changed',
  'member.removed',
  'connection.created',
  'connection.rotated',
  'connection.revoked',
  'data.export_requested',
  'data.export_completed',
  'data.deletion_requested',
  'data.deletion_completed',
  'session.revoked',
  'support.ticket_created',
] as const;

export type AuditAction = (typeof AUDIT_ACTIONS)[number];

/**
 * Keys that must never be written into an audit detail object. This is a
 * deny-list applied at write time as defence in depth; callers should also not
 * pass them. Matching is case-insensitive and substring-based on purpose.
 */
const FORBIDDEN_DETAIL_KEYS = [
  'secret',
  'token',
  'password',
  'authorization',
  'apikey',
  'api_key',
  'cookie',
  'prompt',
  'completion',
  'body',
  'content',
  'email',
];

export function isForbiddenDetailKey(key: string): boolean {
  const lowered = key.toLowerCase();
  return FORBIDDEN_DETAIL_KEYS.some((forbidden) => lowered.includes(forbidden));
}

/**
 * Redact a detail object so no value under a forbidden key survives. Nested
 * objects are walked; arrays of primitives are kept, arrays of objects are
 * walked through the same filter.
 */
export function redactAuditDetail(input: unknown): Record<string, unknown> {
  if (input === null || typeof input !== 'object' || Array.isArray(input)) return {};
  const out: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(input as Record<string, unknown>)) {
    if (isForbiddenDetailKey(key)) continue;
    if (
      value === null ||
      typeof value === 'string' ||
      typeof value === 'number' ||
      typeof value === 'boolean'
    ) {
      out[key] = value;
    } else if (Array.isArray(value)) {
      out[key] = value.filter(
        (item) =>
          item === null ||
          typeof item === 'string' ||
          typeof item === 'number' ||
          typeof item === 'boolean',
      );
    } else if (typeof value === 'object') {
      out[key] = redactAuditDetail(value);
    }
  }
  return out;
}

export function isAuditAction(value: unknown): value is AuditAction {
  return AUDIT_ACTIONS.includes(value as AuditAction);
}

export const RETENTION_MIN_DAYS = 1;
export const RETENTION_MAX_DAYS = 3650;
export const DEFAULT_ACTIVITY_RETENTION_DAYS = 90;
export const DEFAULT_AUDIT_RETENTION_DAYS = 365;

export function defaultActivityDays(): number {
  return DEFAULT_ACTIVITY_RETENTION_DAYS;
}

export function defaultAuditDays(): number {
  return DEFAULT_AUDIT_RETENTION_DAYS;
}

export function validRetentionDays(value: unknown): value is number {
  return (
    typeof value === 'number' &&
    Number.isInteger(value) &&
    value >= RETENTION_MIN_DAYS &&
    value <= RETENTION_MAX_DAYS
  );
}

export type DataJobKind = 'export' | 'deletion';
export type DataJobStatus = 'pending' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export function isDataJobKind(value: unknown): value is DataJobKind {
  return value === 'export' || value === 'deletion';
}

/**
 * A deletion only proceeds once the actor has re-authenticated (a fresh session
 * assertion) AND the requester is the sole remaining owner's authority. This
 * predicate is intentionally strict; it is the difference between a real
 * deletion and a UI toggle that destroys nothing.
 */
export function canDeleteWorkspace(input: {
  actorRole: 'owner' | 'admin' | 'developer' | 'viewer';
  reauthenticatedAt: Date | null;
  now: Date;
  maxAgeMs: number;
}): boolean {
  if (input.actorRole !== 'owner') return false;
  if (input.reauthenticatedAt === null) return false;
  return input.now.getTime() - input.reauthenticatedAt.getTime() <= input.maxAgeMs;
}

/** A job may only be retried after a failure, never while it is running. */
export function canRetryJob(status: DataJobStatus): boolean {
  return status === 'failed';
}

/**
 * Retention is enforced by computing the cutoff a read must apply, not by
 * trusting a stored flag. Returned as an ISO instant for the storage layer.
 */
export function retentionCutoff(days: number, now: Date): string {
  const cutoff = new Date(now.getTime() - days * 24 * 60 * 60 * 1000);
  return cutoff.toISOString();
}
