// Management Postgres adapter (FE025). Append-only audit writes, scoped audit
// reads, durable data-control jobs and retention configuration. Every write
// redacts through the domain filter before it reaches SQL.
import type pg from 'pg';
import { withTransaction } from '../../../platform/db.js';
import type { AuditAction, DataJobKind, DataJobStatus } from '../domain/management.js';

export interface AuditRow {
  readonly eventId: string;
  readonly workspaceId: string | null;
  readonly actorAccountId: string | null;
  readonly action: string;
  readonly resourceType: string;
  readonly resourceId: string | null;
  readonly detail: Record<string, unknown>;
  readonly createdAt: string;
}

export interface DataJobRow {
  readonly jobId: string;
  readonly workspaceId: string | null;
  readonly requestedByAccountId: string;
  readonly kind: DataJobKind;
  readonly status: DataJobStatus;
  readonly error: string | null;
  readonly attempts: number;
  readonly createdAt: string;
  readonly startedAt: string | null;
  readonly finishedAt: string | null;
  /** Present only for a succeeded export. */
  readonly result?: unknown;
}

export interface RetentionPolicy {
  readonly workspaceId: string;
  readonly activityDays: number;
  readonly auditDays: number;
  readonly updatedAt: string;
}

export interface ClosureRow {
  readonly closureId: string;
  readonly workspaceId: string;
  readonly requestedByAccountId: string;
  readonly reason: string | null;
  readonly status: 'pending' | 'completed' | 'cancelled';
  readonly createdAt: string;
  readonly completedAt: string | null;
}

export interface ManagementStore {
  appendAudit(input: {
    eventId: string;
    workspaceId: string | null;
    actorAccountId: string | null;
    action: AuditAction;
    resourceType: string;
    resourceId: string | null;
    detail: Record<string, unknown>;
  }): Promise<void>;
  listAudit(
    scope: { workspaceId?: string; actorAccountId?: string },
    limit: number,
    offset: number,
  ): Promise<{ items: AuditRow[]; total: number }>;
  getRetention(workspaceId: string): Promise<RetentionPolicy | null>;
  setRetention(input: {
    workspaceId: string;
    activityDays: number;
    auditDays: number;
    updatedByAccountId: string;
  }): Promise<RetentionPolicy>;
  createJob(input: {
    jobId: string;
    workspaceId: string | null;
    requestedByAccountId: string;
    kind: DataJobKind;
  }): Promise<DataJobRow>;
  listJobs(workspaceId: string, limit: number): Promise<DataJobRow[]>;
  getJob(workspaceId: string, jobId: string): Promise<DataJobRow | null>;
  finishJob(input: {
    jobId: string;
    status: Extract<DataJobStatus, 'succeeded' | 'failed' | 'cancelled'>;
    result: unknown;
    error: string | null;
  }): Promise<DataJobRow>;
  requestClosure(input: {
    closureId: string;
    workspaceId: string;
    requestedByAccountId: string;
    reason: string | null;
  }): Promise<ClosureRow>;
  getClosure(workspaceId: string): Promise<ClosureRow | null>;
  completeClosure(closureId: string): Promise<void>;
  cancelClosure(closureId: string): Promise<void>;
  /** Real deletion of workspace-scoped runtime data, tenant-scoped. */
  purgeWorkspaceData(workspaceId: string): Promise<{ deleted: Record<string, number> }>;
}

function toAudit(row: Record<string, unknown>): AuditRow {
  return {
    eventId: row['id'] as string,
    workspaceId: (row['workspace_id'] as string | null) ?? null,
    actorAccountId: (row['actor_account_id'] as string | null) ?? null,
    action: row['action'] as string,
    resourceType: row['resource_type'] as string,
    resourceId: (row['resource_id'] as string | null) ?? null,
    detail: (row['detail'] as Record<string, unknown>) ?? {},
    createdAt: new Date(row['created_at'] as string).toISOString(),
  };
}

function toJob(row: Record<string, unknown>): DataJobRow {
  const base: DataJobRow = {
    jobId: row['id'] as string,
    workspaceId: (row['workspace_id'] as string | null) ?? null,
    requestedByAccountId: row['requested_by_account_id'] as string,
    kind: row['kind'] as DataJobKind,
    status: row['status'] as DataJobStatus,
    error: (row['error'] as string | null) ?? null,
    attempts: Number(row['attempts']),
    createdAt: new Date(row['created_at'] as string).toISOString(),
    startedAt: row['started_at'] ? new Date(row['started_at'] as string).toISOString() : null,
    finishedAt: row['finished_at'] ? new Date(row['finished_at'] as string).toISOString() : null,
  };
  return row['result'] === undefined || row['result'] === null
    ? base
    : { ...base, result: row['result'] };
}

export function createManagementStore(pool: pg.Pool): ManagementStore {
  return {
    async appendAudit(input) {
      await pool.query(
        `INSERT INTO management.audit_events
           (id, workspace_id, actor_account_id, action, resource_type, resource_id, detail)
         VALUES ($1,$2,$3,$4,$5,$6,$7)`,
        [
          input.eventId,
          input.workspaceId,
          input.actorAccountId,
          input.action,
          input.resourceType,
          input.resourceId,
          JSON.stringify(input.detail),
        ],
      );
    },

    async listAudit(scope, limit, offset) {
      const conditions: string[] = [];
      const values: unknown[] = [];
      if (scope.workspaceId !== undefined) {
        values.push(scope.workspaceId);
        conditions.push(`workspace_id = $${values.length}`);
      }
      if (scope.actorAccountId !== undefined) {
        values.push(scope.actorAccountId);
        conditions.push(`actor_account_id = $${values.length}`);
      }
      const where = conditions.length > 0 ? `WHERE ${conditions.join(' AND ')}` : '';
      const total = await pool.query(
        `SELECT count(*)::int AS n FROM management.audit_events ${where}`,
        values,
      );
      values.push(limit);
      const limitPlaceholder = `$${values.length}`;
      values.push(offset);
      const offsetPlaceholder = `$${values.length}`;
      const items = await pool.query(
        `SELECT * FROM management.audit_events ${where}
          ORDER BY created_at DESC
          LIMIT ${limitPlaceholder} OFFSET ${offsetPlaceholder}`,
        values,
      );
      return {
        items: items.rows.map((row) => toAudit(row as Record<string, unknown>)),
        total: Number((total.rows[0] as { n: number }).n),
      };
    },

    async getRetention(workspaceId) {
      const result = await pool.query(
        `SELECT * FROM management.retention_policy WHERE workspace_id = $1`,
        [workspaceId],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      if (!row) return null;
      return {
        workspaceId: row['workspace_id'] as string,
        activityDays: Number(row['activity_days']),
        auditDays: Number(row['audit_days']),
        updatedAt: new Date(row['updated_at'] as string).toISOString(),
      };
    },

    async setRetention(input) {
      const result = await pool.query(
        `INSERT INTO management.retention_policy
           (workspace_id, activity_days, audit_days, updated_by_account_id, updated_at)
         VALUES ($1,$2,$3,$4,now())
         ON CONFLICT (workspace_id) DO UPDATE
           SET activity_days = EXCLUDED.activity_days,
               audit_days = EXCLUDED.audit_days,
               updated_by_account_id = EXCLUDED.updated_by_account_id,
               updated_at = now()
         RETURNING *`,
        [input.workspaceId, input.activityDays, input.auditDays, input.updatedByAccountId],
      );
      const row = result.rows[0] as Record<string, unknown>;
      return {
        workspaceId: row['workspace_id'] as string,
        activityDays: Number(row['activity_days']),
        auditDays: Number(row['audit_days']),
        updatedAt: new Date(row['updated_at'] as string).toISOString(),
      };
    },

    async createJob(input) {
      const result = await pool.query(
        `INSERT INTO management.data_jobs
           (id, workspace_id, requested_by_account_id, kind)
         VALUES ($1,$2,$3,$4)
         RETURNING *`,
        [input.jobId, input.workspaceId, input.requestedByAccountId, input.kind],
      );
      return toJob(result.rows[0] as Record<string, unknown>);
    },

    async listJobs(workspaceId, limit) {
      const result = await pool.query(
        `SELECT id, workspace_id, requested_by_account_id, kind, status, error, attempts,
                created_at, started_at, finished_at
           FROM management.data_jobs
          WHERE workspace_id = $1
          ORDER BY created_at DESC
          LIMIT $2`,
        [workspaceId, limit],
      );
      return result.rows.map((row) => toJob(row as Record<string, unknown>));
    },

    async getJob(workspaceId, jobId) {
      const result = await pool.query(
        `SELECT * FROM management.data_jobs WHERE id = $1 AND workspace_id = $2`,
        [jobId, workspaceId],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? toJob(row) : null;
    },

    async finishJob(input) {
      const result = await pool.query(
        `UPDATE management.data_jobs
            SET status = $2,
                result = $3,
                error = $4,
                attempts = attempts + 1,
                finished_at = now()
          WHERE id = $1
          RETURNING *`,
        [
          input.jobId,
          input.status,
          input.result === null ? null : JSON.stringify(input.result),
          input.error,
        ],
      );
      return toJob(result.rows[0] as Record<string, unknown>);
    },

    async requestClosure(input) {
      const result = await pool.query(
        `INSERT INTO management.closure_requests
           (id, workspace_id, requested_by_account_id, reason)
         VALUES ($1,$2,$3,$4)
         ON CONFLICT (workspace_id) DO UPDATE SET reason = EXCLUDED.reason
         RETURNING *`,
        [input.closureId, input.workspaceId, input.requestedByAccountId, input.reason],
      );
      const row = result.rows[0] as Record<string, unknown>;
      return {
        closureId: row['id'] as string,
        workspaceId: row['workspace_id'] as string,
        requestedByAccountId: row['requested_by_account_id'] as string,
        reason: (row['reason'] as string | null) ?? null,
        status: row['status'] as ClosureRow['status'],
        createdAt: new Date(row['created_at'] as string).toISOString(),
        completedAt: row['completed_at']
          ? new Date(row['completed_at'] as string).toISOString()
          : null,
      };
    },

    async getClosure(workspaceId) {
      const result = await pool.query(
        `SELECT * FROM management.closure_requests WHERE workspace_id = $1`,
        [workspaceId],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      if (!row) return null;
      return {
        closureId: row['id'] as string,
        workspaceId: row['workspace_id'] as string,
        requestedByAccountId: row['requested_by_account_id'] as string,
        reason: (row['reason'] as string | null) ?? null,
        status: row['status'] as ClosureRow['status'],
        createdAt: new Date(row['created_at'] as string).toISOString(),
        completedAt: row['completed_at']
          ? new Date(row['completed_at'] as string).toISOString()
          : null,
      };
    },

    async completeClosure(closureId) {
      await pool.query(
        `UPDATE management.closure_requests SET status = 'completed', completed_at = now() WHERE id = $1`,
        [closureId],
      );
    },

    async cancelClosure(closureId) {
      await pool.query(
        `UPDATE management.closure_requests SET status = 'cancelled' WHERE id = $1`,
        [closureId],
      );
    },

    async purgeWorkspaceData(workspaceId) {
      // A real, tenant-scoped deletion of runtime data. The workspace id is the
      // tenant id used by keys, so runtime tables keyed by tenant_id are included.
      // Rows that are append-only by design (audit, usage ledger, feedback
      // aggregates) are retained per policy; the deleted counts are returned so
      // the caller reports exactly what happened rather than a generic success.
      return withTransaction(pool, async (client) => {
        const deleted: Record<string, number> = {};
        const deleteBy = async (table: string, column: string) => {
          const result = await client.query(`DELETE FROM ${table} WHERE ${column} = $1`, [
            workspaceId,
          ]);
          deleted[table] = result.rowCount ?? 0;
        };
        // Support rows hang off tickets, so remove children before the ticket.
        const messages = await client.query(
          `DELETE FROM support.messages
            WHERE ticket_id IN (SELECT id FROM support.tickets WHERE workspace_id = $1)`,
          [workspaceId],
        );
        deleted['support.messages'] = messages.rowCount ?? 0;
        const outbox = await client.query(
          `DELETE FROM support.notification_outbox
            WHERE ticket_id IN (SELECT id FROM support.tickets WHERE workspace_id = $1)`,
          [workspaceId],
        );
        deleted['support.notification_outbox'] = outbox.rowCount ?? 0;
        await deleteBy('support.tickets', 'workspace_id');
        await deleteBy('identity.invitations', 'workspace_id');
        await deleteBy('identity.memberships', 'workspace_id');
        await deleteBy('identity.applications', 'workspace_id');
        // Connection secrets hang off the connection row.
        const secrets = await client.query(
          `DELETE FROM connections.secrets
            WHERE connection_id IN (SELECT id FROM connections.connections WHERE tenant_id = $1)`,
          [workspaceId],
        );
        deleted['connections.secrets'] = secrets.rowCount ?? 0;
        await deleteBy('connections.connections', 'tenant_id');
        await deleteBy('tools.tool_definitions', 'tenant_id');
        await deleteBy('access.limits', 'tenant_id');
        await deleteBy('billing.demo_payments', 'tenant_id');
        await deleteBy('billing.demo_balances', 'tenant_id');
        // The workspace row itself moves to closed rather than being removed, so
        // the closure remains auditable. The status check admits 'closed'
        // (migration 0022 extends the constraint).
        await client.query(
          `UPDATE identity.workspaces SET status = 'closed', updated_at = now() WHERE id = $1`,
          [workspaceId],
        );
        return { deleted };
      });
    },
  };
}
