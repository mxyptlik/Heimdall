// Activity read model (FE023). Durable, tenant-scoped request/decision/attempt
// projection used by the console. Metadata-only by default: no prompts, no
// outputs, no secrets. Uncertain execution is never rendered as success.
import type pg from 'pg';

export type ActivityStatus =
  | 'completed'
  | 'rejected'
  | 'failed'
  | 'cancelled'
  | 'interrupted'
  | 'uncertain'
  | 'in_progress';

export type CostCertainty = 'estimated' | 'reserved' | 'confirmed' | 'uncertain';

export interface ActivityItem {
  readonly requestId: string;
  readonly workspaceId: string;
  readonly applicationId: string | null;
  readonly keyPublicId: string | null;
  readonly decisionId: string | null;
  readonly selectedCandidateId: string | null;
  readonly actualCandidateId: string | null;
  readonly status: ActivityStatus;
  readonly fallbackUsed: boolean;
  readonly selectedToolIds: readonly string[];
  readonly startedAt: Date;
  readonly durationMs: number | null;
  readonly reasonCodes: readonly string[];
  readonly policyVersion: string | null;
  readonly catalogRevision: string | null;
  readonly costCertainty: CostCertainty | null;
  readonly estimatedCostMinor: string | null;
  readonly confirmedCostMinor: string | null;
  readonly currency: string | null;
  readonly contentRetained: boolean;
  readonly outcome: string | null;
}

export interface ActivityWrite {
  readonly requestId: string;
  readonly workspaceId: string;
  readonly applicationId?: string | null;
  readonly keyPublicId?: string | null;
}

export interface ActivityCompletion {
  readonly status: ActivityStatus;
  readonly decisionId?: string | null;
  readonly selectedCandidateId?: string | null;
  readonly actualCandidateId?: string | null;
  readonly fallbackUsed?: boolean;
  readonly selectedToolIds?: readonly string[];
  readonly durationMs?: number | null;
  readonly reasonCodes?: readonly string[];
  readonly policyVersion?: string | null;
  readonly catalogRevision?: string | null;
  readonly costCertainty?: CostCertainty | null;
  readonly estimatedCostMinor?: string | null;
  readonly confirmedCostMinor?: string | null;
  readonly currency?: string | null;
}

export interface ActivityQuery {
  readonly status?: ActivityStatus;
  readonly applicationId?: string;
  readonly candidateId?: string;
  readonly from?: Date;
  readonly to?: Date;
  readonly cursor?: string;
  readonly limit?: number;
}

export interface ActivityPage {
  readonly items: ActivityItem[];
  readonly nextCursor: string | null;
  readonly total: number;
}

export interface ActivityStore {
  /** Begin a request row; idempotent on requestId. */
  beginRequest(input: ActivityWrite): Promise<void>;
  /** Finish a request row with the outcome. Idempotent: the first finish wins. */
  finishRequest(
    requestId: string,
    workspaceId: string,
    completion: ActivityCompletion,
  ): Promise<boolean>;
  getItem(tenantId: string, requestId: string): Promise<ActivityItem | null>;
  list(tenantId: string, query: ActivityQuery): Promise<ActivityPage>;
  attemptsFor(tenantId: string, requestId: string): Promise<AttemptSummary[]>;
}

export interface AttemptSummary {
  readonly attemptId: string;
  readonly candidateId: string;
  readonly status: string;
  readonly startedAt: Date;
  readonly certainty: 'not_started' | 'possibly_started' | 'completed';
}

const STATUS_VALUES: readonly ActivityStatus[] = [
  'completed',
  'rejected',
  'failed',
  'cancelled',
  'interrupted',
  'uncertain',
  'in_progress',
];

export function isActivityStatus(value: unknown): value is ActivityStatus {
  return typeof value === 'string' && (STATUS_VALUES as readonly string[]).includes(value);
}

function mapRow(row: Record<string, unknown>): ActivityItem {
  const tools = row['selected_tool_ids'];
  const reasons = row['reason_codes'];
  return {
    requestId: row['id'] as string,
    workspaceId: row['tenant_id'] as string,
    applicationId: (row['application_id'] as string | null) ?? null,
    keyPublicId: (row['key_public_id'] as string | null) ?? null,
    decisionId: (row['decision_id'] as string | null) ?? null,
    selectedCandidateId: (row['selected_candidate_id'] as string | null) ?? null,
    actualCandidateId: (row['actual_candidate_id'] as string | null) ?? null,
    status: row['status'] as ActivityStatus,
    fallbackUsed: (row['fallback_used'] as boolean) ?? false,
    selectedToolIds: Array.isArray(tools) ? (tools as string[]) : [],
    startedAt: row['started_at'] as Date,
    durationMs: (row['duration_ms'] as number | null) ?? null,
    reasonCodes: Array.isArray(reasons) ? (reasons as string[]) : [],
    policyVersion: (row['policy_version'] as string | null) ?? null,
    catalogRevision: (row['catalog_revision'] as string | null) ?? null,
    costCertainty: (row['cost_certainty'] as CostCertainty | null) ?? null,
    estimatedCostMinor: (row['estimated_cost_minor'] as string | null) ?? null,
    confirmedCostMinor: (row['confirmed_cost_minor'] as string | null) ?? null,
    currency: (row['currency'] as string | null) ?? null,
    contentRetained: (row['content_retained'] as boolean) ?? false,
    outcome: (row['outcome'] as string | null) ?? null,
  };
}

export function createActivityStore(pool: pg.Pool): ActivityStore {
  return {
    async beginRequest(input) {
      await pool.query(
        `INSERT INTO invocation.request_activity
           (id, tenant_id, application_id, key_public_id, status, started_at)
         VALUES ($1, $2, $3, $4, 'in_progress', now())
         ON CONFLICT (id) DO NOTHING`,
        [
          input.requestId,
          input.workspaceId,
          input.applicationId ?? null,
          input.keyPublicId ?? null,
        ],
      );
    },

    async finishRequest(requestId, workspaceId, completion) {
      const result = await pool.query(
        `UPDATE invocation.request_activity
            SET status = $3,
                decision_id = COALESCE($4, decision_id),
                selected_candidate_id = COALESCE($5, selected_candidate_id),
                actual_candidate_id = COALESCE($6, actual_candidate_id),
                fallback_used = COALESCE($7, fallback_used),
                selected_tool_ids = COALESCE($8::jsonb, selected_tool_ids),
                duration_ms = COALESCE($9, duration_ms),
                reason_codes = COALESCE($10::jsonb, reason_codes),
                policy_version = COALESCE($11, policy_version),
                catalog_revision = COALESCE($12, catalog_revision),
                cost_certainty = COALESCE($13, cost_certainty),
                estimated_cost_minor = COALESCE($14, estimated_cost_minor),
                confirmed_cost_minor = COALESCE($15, confirmed_cost_minor),
                currency = COALESCE($16, currency),
                finished_at = now()
          WHERE id = $1 AND tenant_id = $2 AND status = 'in_progress'
          RETURNING id`,
        [
          requestId,
          workspaceId,
          completion.status,
          completion.decisionId ?? null,
          completion.selectedCandidateId ?? null,
          completion.actualCandidateId ?? null,
          completion.fallbackUsed ?? null,
          completion.selectedToolIds === undefined
            ? null
            : JSON.stringify(completion.selectedToolIds),
          completion.durationMs ?? null,
          completion.reasonCodes === undefined ? null : JSON.stringify(completion.reasonCodes),
          completion.policyVersion ?? null,
          completion.catalogRevision ?? null,
          completion.costCertainty ?? null,
          completion.estimatedCostMinor ?? null,
          completion.confirmedCostMinor ?? null,
          completion.currency ?? null,
        ],
      );
      return (result.rowCount ?? 0) > 0;
    },

    async getItem(tenantId, requestId) {
      const rows = await pool.query(
        `SELECT * FROM invocation.request_activity WHERE tenant_id = $1 AND id = $2`,
        [tenantId, requestId],
      );
      const row = rows.rows[0] as Record<string, unknown> | undefined;
      return row ? mapRow(row) : null;
    },

    async list(tenantId, query) {
      const limit = Math.min(100, Math.max(1, Math.floor(query.limit ?? 50)));
      const clauses = ['tenant_id = $1'];
      const params: unknown[] = [tenantId];
      if (query.status !== undefined) {
        params.push(query.status);
        clauses.push(`status = $${params.length}`);
      }
      if (query.applicationId !== undefined) {
        params.push(query.applicationId);
        clauses.push(`application_id = $${params.length}`);
      }
      if (query.candidateId !== undefined) {
        params.push(query.candidateId);
        clauses.push(
          `(selected_candidate_id = $${params.length} OR actual_candidate_id = $${params.length})`,
        );
      }
      if (query.from !== undefined) {
        params.push(query.from.toISOString());
        clauses.push(`started_at >= $${params.length}`);
      }
      if (query.to !== undefined) {
        params.push(query.to.toISOString());
        clauses.push(`started_at <= $${params.length}`);
      }
      if (query.cursor !== undefined) {
        params.push(query.cursor);
        clauses.push(`id < $${params.length}`);
      }
      const where = clauses.join(' AND ');
      const countResult = await pool.query(
        `SELECT count(*)::int AS total FROM invocation.request_activity WHERE ${where}`,
        params,
      );
      const rows = await pool.query(
        `SELECT * FROM invocation.request_activity WHERE ${where} ORDER BY started_at DESC, id DESC LIMIT ${limit}`,
        params,
      );
      const items = rows.rows.map((row) => mapRow(row as Record<string, unknown>));
      const last = items[items.length - 1];
      return {
        items,
        nextCursor: items.length === limit && last !== undefined ? last.requestId : null,
        total: (countResult.rows[0] as { total: number }).total,
      };
    },

    async attemptsFor(tenantId, requestId) {
      const rows = await pool.query(
        `SELECT a.id, a.actual_model, a.state, a.created_at, a.ordinal
           FROM invocation.attempts a
           JOIN invocation.invocation_claims c ON c.id = a.claim_id
          WHERE c.tenant_id = $1 AND c.decision_id = $2
          ORDER BY a.ordinal ASC`,
        [tenantId, requestId],
      );
      return rows.rows.map((row) => {
        const typed = row as Record<string, unknown>;
        const model = typed['actual_model'] as { model?: string } | null;
        return {
          attemptId: typed['id'] as string,
          candidateId: model?.model ?? 'unknown',
          status: typed['state'] as string,
          startedAt: typed['created_at'] as Date,
          certainty: typed['state'] === 'completed' ? 'completed' : 'possibly_started',
        } satisfies AttemptSummary;
      });
    },
  };
}
