// Durable invocation claims and budget ledger (T023). PostgreSQL adapter
// behind the invocation module boundary. Claims are atomic claim-or-get:
// concurrent duplicates share one claim and dispatch at most one provider
// attempt. Same key with a different payload hash is an explicit conflict.
// Leases bound ownership with expiry; recovery marks expired uncompleted
// claims possibly-started without redispatching. Usage reconciles as
// append-only history (late provider usage preserved). Result content stores
// only with explicit opt-in plus TTL; metadata always persists. There is no
// exactly-once model execution: uncertainty is explicit, never hidden.
import {
  makeError,
  type AttemptId,
  type HeimdallError,
  type Money,
  type TenantId,
} from '@heimdall/contracts';
import type pg from 'pg';
import { withTransaction } from '../../../platform/db.js';

export type InvocationResult<T> =
  | { readonly ok: true; readonly value: T }
  | { readonly ok: false; readonly error: HeimdallError };

function fail<T>(
  code: 'INVALID_REQUEST' | 'IDEMPOTENCY_CONFLICT',
  message: string,
): InvocationResult<T> {
  return { ok: false, error: makeError(code, message) };
}

export interface ClaimInputs {
  readonly tenantId: TenantId;
  readonly endpoint: string;
  readonly idempotencyKey: string;
  readonly payloadHash: string;
  readonly decisionId?: string;
  readonly leaseOwner: string;
  readonly leaseTtlMs: number;
  readonly nowIso: string;
}

export interface ClaimOutcome {
  /** 'claimed' for the winner; 'duplicate' shares the existing claim. */
  readonly status: 'claimed' | 'duplicate';
  readonly claimId: number;
}

export interface AttemptRecord {
  readonly attemptId: AttemptId;
  readonly ordinal: number;
  readonly actualModel?: unknown;
  readonly state: string;
}

export function createInvocationStore(pool: pg.Pool) {
  /**
   * Atomically claim or join an idempotency scoped claim. Concurrent
   * duplicates receive the same claim id; only the winner dispatches.
   */
  async function claimAttempt(inputs: ClaimInputs): Promise<InvocationResult<ClaimOutcome>> {
    if (inputs.endpoint.length === 0 || inputs.idempotencyKey.length === 0) {
      return fail('INVALID_REQUEST', 'endpoint and idempotency key are required');
    }
    if (inputs.payloadHash.length !== 64) {
      return fail('INVALID_REQUEST', 'payload hash must be SHA-256 hex');
    }
    const leaseExpires = new Date(Date.parse(inputs.nowIso) + inputs.leaseTtlMs).toISOString();
    return withTransaction(pool, async (client) => {
      const inserted = await client.query(
        `INSERT INTO invocation.invocation_claims
           (tenant_id, endpoint, idempotency_key, decision_id, payload_hash, lease_owner, lease_expires_at, status)
         VALUES ($1, $2, $3, $4, $5, $6, $7, 'claimed')
         ON CONFLICT (tenant_id, endpoint, idempotency_key) DO NOTHING
         RETURNING id`,
        [
          inputs.tenantId,
          inputs.endpoint,
          inputs.idempotencyKey,
          inputs.decisionId ?? null,
          inputs.payloadHash,
          inputs.leaseOwner,
          leaseExpires,
        ],
      );
      const first = inserted.rows[0] as { id: number } | undefined;
      if (first) return { ok: true as const, value: { status: 'claimed', claimId: first.id } };
      const existing = await client.query(
        `SELECT id, payload_hash FROM invocation.invocation_claims
         WHERE tenant_id = $1 AND endpoint = $2 AND idempotency_key = $3`,
        [inputs.tenantId, inputs.endpoint, inputs.idempotencyKey],
      );
      const row = existing.rows[0] as { id: number; payload_hash: string | null } | undefined;
      if (!row) {
        return fail(
          'INVALID_REQUEST',
          'claim vanished during contention',
        ) as InvocationResult<ClaimOutcome>;
      }
      if (row.payload_hash !== null && row.payload_hash !== inputs.payloadHash) {
        return fail(
          'IDEMPOTENCY_CONFLICT',
          'same idempotency key with a different payload',
        ) as InvocationResult<ClaimOutcome>;
      }
      return { ok: true as const, value: { status: 'duplicate', claimId: row.id } };
    });
  }

  /** Record one attempt under a claim. Duplicate ordinals lose: at most one dispatch. */
  async function recordAttempt(
    claimId: number,
    record: AttemptRecord,
  ): Promise<InvocationResult<void>> {
    try {
      await pool.query(
        `INSERT INTO invocation.attempts (id, claim_id, ordinal, actual_model, state)
         VALUES ($1, $2, $3, $4, $5)`,
        [
          record.attemptId,
          claimId,
          record.ordinal,
          record.actualModel === undefined ? null : JSON.stringify(record.actualModel),
          record.state,
        ],
      );
    } catch (error) {
      const code = (error as { code?: string }).code;
      if (code === '23505') return fail('INVALID_REQUEST', 'duplicate attempt ordinal for claim');
      if (code === '23503') return fail('INVALID_REQUEST', 'attempt references an unknown claim');
      throw error;
    }
    return { ok: true, value: undefined };
  }

  async function updateClaimStatus(claimId: number, status: string): Promise<void> {
    await pool.query(`UPDATE invocation.invocation_claims SET status = $2 WHERE id = $1`, [
      claimId,
      status,
    ]);
  }

  async function getClaimStatus(claimId: number): Promise<string | null> {
    const rows = await pool.query(`SELECT status FROM invocation.invocation_claims WHERE id = $1`, [
      claimId,
    ]);
    const row = rows.rows[0] as { status: string } | undefined;
    return row ? row.status : null;
  }

  /**
   * Recover expired uncompleted claims after a crash window: mark them
   * possibly-started and their reservations uncertain. Never redispatches;
   * never fabricates usage.
   */
  async function recoverExpiredClaims(nowIso: string): Promise<number[]> {
    const stale = await pool.query(
      `UPDATE invocation.invocation_claims SET status = 'possibly_started'
       WHERE lease_expires_at IS NOT NULL AND lease_expires_at <= $1 AND status = 'claimed'
       RETURNING id`,
      [nowIso],
    );
    return (stale.rows as { id: number }[]).map((row) => row.id);
  }

  async function reserveBudget(
    tenantId: TenantId,
    amount: Money,
    state: 'reserved' | 'confirmed' | 'uncertain',
  ): Promise<number> {
    const rows = await pool.query(
      `INSERT INTO invocation.budget_reservations (tenant_id, amount, state)
       VALUES ($1, $2, $3) RETURNING id`,
      [tenantId, JSON.stringify(amount), state],
    );
    return (rows.rows[0] as { id: number }).id;
  }

  async function settleBudgetReservation(
    id: number,
    state: 'confirmed' | 'uncertain',
  ): Promise<void> {
    await pool.query(`UPDATE invocation.budget_reservations SET state = $2 WHERE id = $1`, [
      id,
      state,
    ]);
  }

  async function reconcileUsage(
    attemptId: AttemptId,
    usage: unknown,
    cost: Money | undefined,
    certainty: string,
  ): Promise<void> {
    await pool.query(
      `INSERT INTO invocation.usage_ledger (attempt_id, usage, cost, certainty)
       VALUES ($1, $2, $3, $4)`,
      [attemptId, JSON.stringify(usage), cost ? JSON.stringify(cost) : null, certainty],
    );
  }

  async function usageHistory(attemptId: AttemptId): Promise<unknown[]> {
    const rows = await pool.query(
      `SELECT usage FROM invocation.usage_ledger WHERE attempt_id = $1 ORDER BY recorded_at, id`,
      [attemptId],
    );
    return (rows.rows as { usage: unknown }[]).map((row) => row.usage);
  }

  /**
   * Store replayable result content only with explicit opt-in plus TTL.
   * Opt-out stores nothing and still reports success: metadata persistence
   * never implies content retention.
   */
  async function storeResultContent(
    attemptId: AttemptId,
    content: unknown,
    retain: boolean,
    expiresAt: string,
  ): Promise<void> {
    if (!retain) return;
    await pool.query(
      `INSERT INTO invocation.result_content (attempt_id, content, expires_at)
       VALUES ($1, $2, $3)
       ON CONFLICT (attempt_id) DO UPDATE
         SET content = EXCLUDED.content, expires_at = EXCLUDED.expires_at`,
      [attemptId, JSON.stringify(content), expiresAt],
    );
  }

  async function readResultContent(attemptId: AttemptId, nowIso: string): Promise<unknown | null> {
    const rows = await pool.query(
      `SELECT content FROM invocation.result_content WHERE attempt_id = $1 AND expires_at > $2`,
      [attemptId, nowIso],
    );
    const row = rows.rows[0] as { content: unknown } | undefined;
    return row ? row.content : null;
  }

  return {
    claimAttempt,
    recordAttempt,
    updateClaimStatus,
    getClaimStatus,
    recoverExpiredClaims,
    reserveBudget,
    settleBudgetReservation,
    reconcileUsage,
    usageHistory,
    storeResultContent,
    readResultContent,
  };
}

export type InvocationStore = ReturnType<typeof createInvocationStore>;
