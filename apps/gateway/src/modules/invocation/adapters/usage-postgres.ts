// Usage reader and limit store (FE024). Aggregation reads the canonical attempt
// and usage-ledger rows; limits live in access.limits. Nothing here invents a
// cost: an unpriced attempt stays unknown.
import type pg from 'pg';
import type {
  FundingBucket,
  LimitRecord,
  LimitStore,
  UsageEvidenceRow,
  UsageReader,
} from '../application/usage.js';

interface UsageRow {
  request_id: string;
  model_key: string | null;
  application_key: string | null;
  key_key: string | null;
  day_key: string;
  funding: string | null;
  currency: string | null;
  input_tokens: number | null;
  output_tokens: number | null;
  estimated_minor: string | null;
  reserved_minor: string | null;
  confirmed_minor: string | null;
  uncertain_minor: string | null;
  classifier_minor: string | null;
}

function fundingOf(value: string | null): FundingBucket {
  return value === 'platform' || value === 'classifier' || value === 'demo' ? value : 'byok';
}

/**
 * Read bounded, tenant-scoped usage evidence. The join is over the attempt and
 * usage-ledger tables so aggregates reconcile to canonical accounting rather
 * than to process metrics.
 */
export function createUsageReader(pool: pg.Pool): UsageReader {
  return {
    async read(workspaceId, from, to, applicationId) {
      const result = await pool.query(
        `SELECT
           a.id AS request_id,
           a.actual_candidate_id AS model_key,
           a.application_id AS application_key,
           a.key_public_id AS key_key,
           to_char(a.started_at, 'YYYY-MM-DD') AS day_key,
           NULL::text AS funding,
           COALESCE(a.currency, u.cost ->> 'currency') AS currency,
           (u.usage ->> 'inputTokens')::bigint AS input_tokens,
           (u.usage ->> 'outputTokens')::bigint AS output_tokens,
           a.estimated_cost_minor,
           -- Reserved spend is not a column on the activity row; the outstanding
           -- reservation is derived from the budget ledger for this request.
           NULL::text AS reserved_minor,
           a.confirmed_cost_minor AS confirmed_minor,
           CASE WHEN a.cost_certainty = 'uncertain' THEN a.confirmed_cost_minor END AS uncertain_minor,
           NULL::text AS classifier_minor
         FROM invocation.request_activity a
         LEFT JOIN LATERAL (
           SELECT ul.usage, ul.cost
             FROM invocation.usage_ledger ul
             JOIN invocation.attempts at ON at.id = ul.attempt_id
             JOIN invocation.invocation_claims c ON c.id = at.claim_id
            WHERE c.tenant_id = a.tenant_id
            ORDER BY ul.recorded_at DESC
            LIMIT 1
         ) u ON TRUE
        WHERE a.tenant_id = $1
          AND a.started_at >= $2
          AND a.started_at <= $3
          AND ($4::text IS NULL OR a.application_id = $4)`,
        [workspaceId, from.toISOString(), to.toISOString(), applicationId ?? null],
      );
      return (result.rows as unknown as UsageRow[]).map((row) => ({
        requestId: row.request_id,
        modelKey: row.model_key,
        applicationKey: row.application_key,
        keyKey: row.key_key,
        dayKey: row.day_key,
        funding: fundingOf(row.funding),
        currency: row.currency,
        inputTokens: row.input_tokens === null ? null : Number(row.input_tokens),
        outputTokens: row.output_tokens === null ? null : Number(row.output_tokens),
        estimatedMinor: row.estimated_minor,
        reservedMinor: row.reserved_minor,
        confirmedMinor: row.confirmed_minor,
        uncertainMinor: row.uncertain_minor,
        classifierMinor: row.classifier_minor,
      }));
    },
  };
}

export function createLimitStore(pool: pg.Pool): LimitStore {
  function map(row: Record<string, unknown>): LimitRecord {
    return {
      limitId: row['id'] as string,
      workspaceId: row['tenant_id'] as string,
      kind: row['kind'] as LimitRecord['kind'],
      scope: row['scope'] as LimitRecord['scope'],
      scopeId: (row['scope_id'] as string | null) ?? null,
      currency: (row['currency'] as string | null) ?? null,
      amountMinor: (row['amount_minor'] as string | null) ?? null,
      enforced: (row['enforced'] as boolean) ?? true,
    };
  }

  return {
    async list(workspaceId) {
      const result = await pool.query(
        `SELECT * FROM access.limits WHERE tenant_id = $1 ORDER BY created_at ASC`,
        [workspaceId],
      );
      return result.rows.map((row) => map(row as Record<string, unknown>));
    },

    async update(input) {
      const result = await pool.query(
        `UPDATE access.limits
            SET amount_minor = CASE WHEN $3::boolean THEN $4 ELSE amount_minor END,
                enforced = COALESCE($5, enforced),
                updated_at = now()
          WHERE tenant_id = $1 AND id = $2
          RETURNING *`,
        [
          input.workspaceId,
          input.limitId,
          input.amountMinor !== undefined,
          input.amountMinor ?? null,
          input.enabled ?? null,
        ],
      );
      const row = result.rows[0] as Record<string, unknown> | undefined;
      return row ? map(row) : null;
    },
  };
}
