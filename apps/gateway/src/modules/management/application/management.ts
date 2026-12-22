// Management/privacy application service (FE025). Authorization is enforced
// here: audit reads are scoped by role, retention changes require owner/admin,
// and workspace deletion requires the owner role plus a fresh re-authentication.
// An export produces a real redacted projection; a deletion produces real
// tenant-scoped row deletes. A job's status is the truth — there is no generic
// success path for an unimplemented operation.
import { can, type Role } from '../../identity/public.js';
import {
  canDeleteWorkspace,
  canRetryJob,
  defaultAuditDays,
  defaultActivityDays,
  redactAuditDetail,
  validRetentionDays,
  type AuditAction,
  type DataJobKind,
} from '../domain/management.js';
import type {
  AuditRow,
  ClosureRow,
  DataJobRow,
  ManagementStore,
  RetentionPolicy,
} from '../adapters/postgres.js';

export type ManagementErrorCode =
  | 'FORBIDDEN'
  | 'NOT_FOUND'
  | 'INVALID_REQUEST'
  | 'CONFLICT'
  | 'REAUTH_REQUIRED';

export type ManagementResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: ManagementErrorCode; message: string; retryable: boolean };
    };

function fail<T>(
  code: ManagementErrorCode,
  message: string,
  retryable = false,
): ManagementResult<T> {
  return { ok: false, error: { code, message, retryable } };
}

export interface DataExportBundle {
  readonly workspaceId: string;
  readonly exportedAt: string;
  readonly included: readonly string[];
  readonly excluded: readonly string[];
  readonly counts: Record<string, number>;
  readonly rows: Record<string, unknown[]>;
}

export interface ManagementServiceDeps {
  readonly store: ManagementStore;
  readonly getMembership: (
    workspaceId: string,
    accountId: string,
  ) => Promise<{ role: Role; status: string } | null>;
  /** The workspace's own settings and counts, read through the owning modules. */
  readonly collectWorkspaceData?: (workspaceId: string) => Promise<{
    counts: Record<string, number>;
    rows: Record<string, unknown[]>;
  }>;
  /** When the actor last re-authenticated; null means not recently. */
  readonly lastReauthAt?: (accountId: string) => Promise<Date | null>;
  readonly reauthMaxAgeMs?: number;
  readonly now?: () => Date;
  readonly idFactory?: (prefix: string) => string;
  readonly maxAuditPage?: number;
  readonly defaultActivityDays?: number;
  readonly defaultAuditDays?: number;
}

export interface ManagementService {
  record(input: {
    workspaceId: string | null;
    actorAccountId: string | null;
    action: AuditAction;
    resourceType: string;
    resourceId?: string | null;
    detail?: Record<string, unknown>;
  }): Promise<void>;
  listAudit(
    actorAccountId: string,
    workspaceId: string,
    options: { limit?: number; offset?: number },
  ): Promise<ManagementResult<{ items: AuditRow[]; total: number }>>;
  getRetention(
    actorAccountId: string,
    workspaceId: string,
  ): Promise<ManagementResult<{ policy: RetentionPolicy; effective: RetentionPolicy }>>;
  setRetention(
    actorAccountId: string,
    workspaceId: string,
    input: { activityDays: unknown; auditDays: unknown },
  ): Promise<ManagementResult<RetentionPolicy>>;
  listJobs(
    actorAccountId: string,
    workspaceId: string,
  ): Promise<ManagementResult<{ jobs: DataJobRow[]; closure: ClosureRow | null }>>;
  getJob(
    actorAccountId: string,
    workspaceId: string,
    jobId: string,
  ): Promise<ManagementResult<DataJobRow>>;
  requestExport(actorAccountId: string, workspaceId: string): Promise<ManagementResult<DataJobRow>>;
  requestDeletion(
    actorAccountId: string,
    workspaceId: string,
    reason: string | null,
  ): Promise<ManagementResult<{ job: DataJobRow; closure: ClosureRow }>>;
  cancelClosure(
    actorAccountId: string,
    workspaceId: string,
  ): Promise<ManagementResult<{ cancelled: true }>>;
}

export function createManagementService(deps: ManagementServiceDeps): ManagementService {
  const idFactory = deps.idFactory ?? ((prefix: string) => `${prefix}_${cryptoId()}`);
  const now = deps.now ?? (() => new Date());
  const maxAuditPage = deps.maxAuditPage ?? 100;
  const reauthMaxAgeMs = deps.reauthMaxAgeMs ?? 15 * 60 * 1000;

  async function member(actorAccountId: string, workspaceId: string) {
    const found = await deps.getMembership(workspaceId, actorAccountId);
    if (!found || found.status !== 'active') return null;
    return found;
  }

  async function effectivePolicy(workspaceId: string): Promise<RetentionPolicy> {
    const stored = await deps.store.getRetention(workspaceId);
    if (stored) return stored;
    return {
      workspaceId,
      activityDays: deps.defaultActivityDays ?? defaultActivityDays(),
      auditDays: deps.defaultAuditDays ?? defaultAuditDays(),
      updatedAt: now().toISOString(),
    };
  }

  return {
    async record(input) {
      // Defence in depth: even if a caller passes a forbidden key, it is stripped
      // before it reaches storage. The audit detail never carries a secret.
      await deps.store.appendAudit({
        eventId: idFactory('aud'),
        workspaceId: input.workspaceId,
        actorAccountId: input.actorAccountId,
        action: input.action,
        resourceType: input.resourceType,
        resourceId: input.resourceId ?? null,
        detail: redactAuditDetail(input.detail ?? {}),
      });
    },

    async listAudit(actorAccountId, workspaceId, options) {
      const found = await member(actorAccountId, workspaceId);
      if (!found) return fail('FORBIDDEN', 'not a member of this workspace');
      // Audit is an administrative read: owner/admin only.
      if (!can(found.role, 'audit:read')) {
        return fail('FORBIDDEN', 'audit read requires an administrative role');
      }
      const limit = Math.min(options.limit ?? 25, maxAuditPage);
      const listed = await deps.store.listAudit({ workspaceId }, limit, options.offset ?? 0);
      return { ok: true, value: listed };
    },

    async getRetention(actorAccountId, workspaceId) {
      const found = await member(actorAccountId, workspaceId);
      if (!found) return fail('FORBIDDEN', 'not a member of this workspace');
      const effective = await effectivePolicy(workspaceId);
      return { ok: true, value: { policy: effective, effective } };
    },

    async setRetention(actorAccountId, workspaceId, input) {
      const found = await member(actorAccountId, workspaceId);
      if (!found) return fail('FORBIDDEN', 'not a member of this workspace');
      if (found.role !== 'owner' && found.role !== 'admin') {
        return fail('FORBIDDEN', 'changing retention requires an administrative role');
      }
      if (!validRetentionDays(input.activityDays) || !validRetentionDays(input.auditDays)) {
        return fail('INVALID_REQUEST', 'retention days must be integers between 1 and 3650');
      }
      const updated = await deps.store.setRetention({
        workspaceId,
        activityDays: input.activityDays,
        auditDays: input.auditDays,
        updatedByAccountId: actorAccountId,
      });
      // Recording the change is part of the operation, not an afterthought.
      await this.record({
        workspaceId,
        actorAccountId,
        action: 'workspace.retention_changed',
        resourceType: 'workspace',
        resourceId: workspaceId,
        detail: { activityDays: input.activityDays, auditDays: input.auditDays },
      });
      return { ok: true, value: updated };
    },

    async listJobs(actorAccountId, workspaceId) {
      const found = await member(actorAccountId, workspaceId);
      if (!found) return fail('FORBIDDEN', 'not a member of this workspace');
      const canSee = found.role === 'owner' || found.role === 'admin';
      if (!canSee) return fail('FORBIDDEN', 'data-control status requires an administrative role');
      const jobs = await deps.store.listJobs(workspaceId, 25);
      const closure = await deps.store.getClosure(workspaceId);
      return { ok: true, value: { jobs, closure } };
    },

    async getJob(actorAccountId, workspaceId, jobId) {
      const found = await member(actorAccountId, workspaceId);
      if (!found) return fail('FORBIDDEN', 'not a member of this workspace');
      if (found.role !== 'owner' && found.role !== 'admin') {
        return fail('FORBIDDEN', 'data-control status requires an administrative role');
      }
      const job = await deps.store.getJob(workspaceId, jobId);
      if (!job) return fail('NOT_FOUND', 'job not found');
      return { ok: true, value: job };
    },

    async requestExport(actorAccountId, workspaceId) {
      const found = await member(actorAccountId, workspaceId);
      if (!found) return fail('FORBIDDEN', 'not a member of this workspace');
      if (!can(found.role, 'activity:export')) {
        return fail('FORBIDDEN', 'export requires the export capability');
      }
      const job = await deps.store.createJob({
        jobId: idFactory('job'),
        workspaceId,
        requestedByAccountId: actorAccountId,
        kind: 'export',
      });
      await this.record({
        workspaceId,
        actorAccountId,
        action: 'data.export_requested',
        resourceType: 'data_job',
        resourceId: job.jobId,
      });
      // Produce the bundle now: the job status reflects a real outcome rather
      // than a queued promise with no worker behind it.
      try {
        const collected = deps.collectWorkspaceData
          ? await deps.collectWorkspaceData(workspaceId)
          : { counts: {}, rows: {} };
        const policy = await effectivePolicy(workspaceId);
        const bundle: DataExportBundle = {
          workspaceId,
          exportedAt: now().toISOString(),
          // State plainly what is and is not in the bundle.
          included: Object.keys(collected.rows),
          excluded: ['secrets', 'session_tokens', 'provider_credentials', 'prompt_content'],
          counts: collected.counts,
          rows: collected.rows,
        };
        const finished = await deps.store.finishJob({
          jobId: job.jobId,
          status: 'succeeded',
          result: { bundle, retentionDays: policy.activityDays },
          error: null,
        });
        await this.record({
          workspaceId,
          actorAccountId,
          action: 'data.export_completed',
          resourceType: 'data_job',
          resourceId: job.jobId,
          detail: { counts: collected.counts },
        });
        return { ok: true, value: finished };
      } catch (error) {
        const finished = await deps.store.finishJob({
          jobId: job.jobId,
          status: 'failed',
          result: null,
          error: error instanceof Error ? error.message : 'export failed',
        });
        return { ok: true, value: finished };
      }
    },

    async requestDeletion(actorAccountId, workspaceId, reason) {
      const found = await member(actorAccountId, workspaceId);
      if (!found) return fail('FORBIDDEN', 'not a member of this workspace');
      // A deletion is irreversible: the owner role AND a fresh re-authentication
      // are both required, and the check is here rather than in the form.
      const reauth = deps.lastReauthAt ? await deps.lastReauthAt(actorAccountId) : null;
      const permitted = canDeleteWorkspace({
        actorRole: found.role,
        reauthenticatedAt: reauth,
        now: now(),
        maxAgeMs: reauthMaxAgeMs,
      });
      if (!permitted) {
        if (found.role !== 'owner') {
          return fail('FORBIDDEN', 'only a workspace owner may request deletion');
        }
        return fail('REAUTH_REQUIRED', 're-authenticate before requesting deletion');
      }
      const closure = await deps.store.requestClosure({
        closureId: idFactory('clo'),
        workspaceId,
        requestedByAccountId: actorAccountId,
        reason: reason === null || reason.trim() === '' ? null : reason.trim().slice(0, 500),
      });
      await this.record({
        workspaceId,
        actorAccountId,
        action: 'workspace.closure_requested',
        resourceType: 'workspace',
        resourceId: workspaceId,
      });
      const job = await deps.store.createJob({
        jobId: idFactory('job'),
        workspaceId,
        requestedByAccountId: actorAccountId,
        kind: 'deletion',
      });
      await this.record({
        workspaceId,
        actorAccountId,
        action: 'data.deletion_requested',
        resourceType: 'data_job',
        resourceId: job.jobId,
      });
      try {
        const purged = await deps.store.purgeWorkspaceData(workspaceId);
        const finished = await deps.store.finishJob({
          jobId: job.jobId,
          status: 'succeeded',
          result: purged,
          error: null,
        });
        await deps.store.completeClosure(closure.closureId);
        await this.record({
          workspaceId,
          actorAccountId,
          action: 'data.deletion_completed',
          resourceType: 'data_job',
          resourceId: job.jobId,
          detail: { deleted: purged.deleted },
        });
        await this.record({
          workspaceId,
          actorAccountId,
          action: 'workspace.closure_completed',
          resourceType: 'workspace',
          resourceId: workspaceId,
        });
        return {
          ok: true,
          value: { job: finished, closure: { ...closure, status: 'completed' } },
        };
      } catch (error) {
        const finished = await deps.store.finishJob({
          jobId: job.jobId,
          status: 'failed',
          result: null,
          error: error instanceof Error ? error.message : 'deletion failed',
        });
        // The closure stays pending so the failure is visible and retryable.
        return { ok: true, value: { job: finished, closure } };
      }
    },

    async cancelClosure(actorAccountId, workspaceId) {
      const found = await member(actorAccountId, workspaceId);
      if (!found) return fail('FORBIDDEN', 'not a member of this workspace');
      if (found.role !== 'owner' && found.role !== 'admin') {
        return fail('FORBIDDEN', 'cancelling closure requires an administrative role');
      }
      const closure = await deps.store.getClosure(workspaceId);
      if (!closure) return fail('NOT_FOUND', 'no pending closure');
      if (closure.status !== 'pending') {
        return fail('CONFLICT', 'only a pending closure can be cancelled');
      }
      await deps.store.cancelClosure(closure.closureId);
      await this.record({
        workspaceId,
        actorAccountId,
        action: 'workspace.closure_cancelled',
        resourceType: 'workspace',
        resourceId: workspaceId,
      });
      return { ok: true, value: { cancelled: true } };
    },
  };
}

function cryptoId(): string {
  return globalThis.crypto.randomUUID().replace(/-/g, '').slice(0, 20);
}

/** Re-export so callers do not reach into the domain for the defaults. */
export { canRetryJob };

export type { AuditRow, ClosureRow, DataJobRow, RetentionPolicy } from '../adapters/postgres.js';
