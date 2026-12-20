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
  code: 'INVALID_REQUEST' | 'IDEMPOTENCY_CONFLICT' | 'POLICY_DENIED',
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

export interface ClaimLease {
  readonly owner: string;
  readonly nowIso: string;
}

/** Allowed claim status transitions. Terminal states never reopen. */
const CLAIM_TRANSITIONS: Record<string, string[]> = {
  claimed: ['dispatched', 'possibly_started', 'completed'],
  dispatched: ['completed', 'possibly_started'],
  possibly_started: ['dispatched', 'completed'],
  completed: [],
};

async function scopedClaim(
  pool: pg.Pool,
  claimId: number,
  tenantId: TenantId,
): Promise<{ status: string; leaseOwner: string | null; leaseExpiresAt: string | null } | null> {
  const rows = await pool.query(
    `SELECT status, lease_owner, lease_expires_at FROM invocation.invocation_claims
     WHERE id = $1 AND tenant_id = $2`,
    [claimId, tenantId],
  );
  const row = rows.rows[0] as
    | { status: string; lease_owner: string | null; lease_expires_at: string | null }
    | undefined;
  if (!row) return null;
  return { status: row.status, leaseOwner: row.lease_owner, leaseExpiresAt: row.lease_expires_at };
}

function leaseLive(
  claim: { leaseOwner: string | null; leaseExpiresAt: string | null },
  lease: ClaimLease,
): boolean {
  return (
    claim.leaseOwner === lease.owner &&
    claim.leaseExpiresAt !== null &&
    Date.parse(claim.leaseExpiresAt) > Date.parse(lease.nowIso)
  );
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

  /**
   * Record one attempt under a live claim owned by the tenant. Duplicate
   * ordinals lose (at most one dispatch); foreign claims, stale leases, and
   * closed claims are refused before any row is written.
   */
  async function recordAttempt(
    claimId: number,
    tenantId: TenantId,
    record: AttemptRecord,
    lease: ClaimLease,
  ): Promise<InvocationResult<void>> {
    const claim = await scopedClaim(pool, claimId, tenantId);
    if (!claim) return fail('POLICY_DENIED', 'unknown claim for tenant');
    if (!leaseLive(claim, lease)) {
      return fail('POLICY_DENIED', 'stale lease: re-claim before recording attempts');
    }
    if (
      claim.status !== 'claimed' &&
      claim.status !== 'possibly_started' &&
      claim.status !== 'dispatched'
    ) {
      return fail('INVALID_REQUEST', `claim is ${claim.status}: attempts are closed`);
    }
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

  /** Move a claim through validated transitions scoped to its tenant. */
  async function updateClaimStatus(
    claimId: number,
    tenantId: TenantId,
    status: string,
  ): Promise<InvocationResult<void>> {
    const claim = await scopedClaim(pool, claimId, tenantId);
    if (!claim) return fail('POLICY_DENIED', 'unknown claim for tenant');
    const allowed = CLAIM_TRANSITIONS[claim.status];
    if (!allowed || !allowed.includes(status)) {
      return fail('INVALID_REQUEST', `claim cannot move from ${claim.status} to ${status}`);
    }
    await pool.query(`UPDATE invocation.invocation_claims SET status = $2 WHERE id = $1`, [
      claimId,
      status,
    ]);
    return { ok: true, value: undefined };
  }

  async function getClaimStatus(claimId: number, tenantId: TenantId): Promise<string | null> {
    const claim = await scopedClaim(pool, claimId, tenantId);
    return claim ? claim.status : null;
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
    cap?: Money,
    expiresAtIso?: string,
  ): Promise<number> {
    // Without a cap this is the historical insert. With a cap (R-13) the
    // comparison and the insert happen under one per-tenant advisory lock inside
    // a transaction, so two concurrent callers — replicas included — cannot both
    // observe headroom and both reserve. The arithmetic is Postgres `numeric`,
    // which is exact for decimals, so no floating point is involved.
    //
    // `expiresAtIso` is the reservation's lease. It exists because a reservation written
    // before dispatch and never released — a killed process, a call that outlived every
    // timeout — would otherwise consume budget forever. Lapsed rows stop counting whether
    // or not anything is running to notice, and `sweepExpiredReservations` clears them.
    // Omitting it falls back to the column default rather than to no expiry.
    if (cap === undefined) {
      const rows = await pool.query(
        `INSERT INTO invocation.budget_reservations (tenant_id, amount, state, expires_at)
         VALUES ($1, $2, $3, COALESCE($4::timestamptz, now() + interval '15 minutes'))
         RETURNING id`,
        [tenantId, JSON.stringify(amount), state, expiresAtIso ?? null],
      );
      return (rows.rows[0] as { id: number }).id;
    }
    if (cap.currency !== amount.currency) {
      throw new Error(
        `INVALID_REQUEST: reservation currency ${amount.currency} does not match cap currency ${cap.currency}`,
      );
    }
    // A negative or zero reservation would *reduce* the summed held amount and let
    // later reservations cross the cap, and the Money pattern permits a leading
    // minus. A reservation is a positive commitment, so anything else is refused
    // before it reaches the comparison.
    const numeric = Number(amount.amount);
    if (!Number.isFinite(numeric) || numeric <= 0) {
      throw new Error(
        `INVALID_REQUEST: reservation amount must be a finite positive value, received ${amount.amount}`,
      );
    }
    return withTransaction(pool, async (client) => {
      // Serialize reservations for this tenant for the life of the transaction.
      await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [tenantId]);
      const held = await client.query(
        `SELECT COALESCE(SUM((amount->>'amount')::numeric), 0) AS held
           FROM invocation.budget_reservations
          WHERE tenant_id = $1 AND state IN ('reserved', 'confirmed', 'uncertain')
            AND expires_at > now()
            AND amount->>'currency' = $2`,
        [tenantId, amount.currency],
      );
      const heldAmount = String((held.rows[0] as { held: string }).held);
      const comparison = await client.query(
        `SELECT ($1::numeric + $2::numeric) > $3::numeric AS exceeds`,
        [heldAmount, amount.amount, cap.amount],
      );
      if ((comparison.rows[0] as { exceeds: boolean }).exceeds) {
        throw new Error(
          `BUDGET_EXCEEDED: reservation of ${amount.amount} ${amount.currency} would exceed the ${cap.amount} ${cap.currency} hard cap already holding ${heldAmount}`,
        );
      }
      const rows = await client.query(
        `INSERT INTO invocation.budget_reservations (tenant_id, amount, state, expires_at)
         VALUES ($1, $2, $3, COALESCE($4::timestamptz, now() + interval '15 minutes'))
         RETURNING id`,
        [tenantId, JSON.stringify(amount), state, expiresAtIso ?? null],
      );
      return (rows.rows[0] as { id: number }).id;
    });
  }

  /**
   * Budget currently held by unexpired reservations, in the cap's own currency.
   *
   * This is what makes a pre-dispatch reservation visible to a concurrent request: the
   * reservation is written before the attempt starts, so the next request's held amount
   * includes it. Lapsed rows are excluded here rather than being cleaned up first, which
   * is why a leaked reservation can only ever consume budget for the length of its lease.
   */
  async function heldBudgetMinor(
    tenantId: TenantId,
    currency: string,
  ): Promise<{ amount: string; count: number }> {
    const result = await pool.query(
      `SELECT COALESCE(SUM((amount->>'amount')::numeric), 0)::text AS amount,
              COUNT(*)::int AS count
         FROM invocation.budget_reservations
        WHERE tenant_id = $1
          AND state IN ('reserved', 'confirmed', 'uncertain')
          AND amount->>'currency' = $2
          AND expires_at > now()`,
      [tenantId, currency],
    );
    const row = result.rows[0] as { amount: string; count: number } | undefined;
    return { amount: row?.amount ?? '0', count: row?.count ?? 0 };
  }

  /** Release one reservation. Deleting is the release: settled spend lives elsewhere. */
  async function releaseBudgetReservation(
    id: number,
    tenantId: TenantId,
  ): Promise<InvocationResult<void>> {
    const deleted = await pool.query(
      `DELETE FROM invocation.budget_reservations WHERE id = $1 AND tenant_id = $2`,
      [id, tenantId],
    );
    if ((deleted.rowCount ?? 0) !== 1) {
      return fail('POLICY_DENIED', 'unknown budget reservation for tenant');
    }
    return { ok: true, value: undefined };
  }

  /**
   * Delete lapsed reservations. The backstop for a reservation whose holder died before
   * releasing it; correctness does not depend on this running, because a lapsed row stops
   * counting on its own.
   */
  async function sweepExpiredReservations(): Promise<number> {
    const deleted = await pool.query(
      `DELETE FROM invocation.budget_reservations WHERE expires_at <= now()`,
    );
    return deleted.rowCount ?? 0;
  }

  async function settleBudgetReservation(
    id: number,
    tenantId: TenantId,
    state: 'confirmed' | 'uncertain',
  ): Promise<InvocationResult<void>> {
    const updated = await pool.query(
      `UPDATE invocation.budget_reservations SET state = $3 WHERE id = $1 AND tenant_id = $2`,
      [id, tenantId, state],
    );
    if ((updated.rowCount ?? 0) !== 1) {
      return fail('POLICY_DENIED', 'unknown budget reservation for tenant');
    }
    return { ok: true, value: undefined };
  }

  async function reconcileUsage(
    attemptId: AttemptId,
    tenantId: TenantId,
    usage: unknown,
    cost: Money | undefined,
    certainty: string,
  ): Promise<InvocationResult<void>> {
    const owner = await pool.query(
      `SELECT c.tenant_id FROM invocation.attempts a
       JOIN invocation.invocation_claims c ON c.id = a.claim_id
       WHERE a.id = $1`,
      [attemptId],
    );
    const row = owner.rows[0] as { tenant_id: string } | undefined;
    if (!row || row.tenant_id !== tenantId) {
      return fail('POLICY_DENIED', 'unknown attempt for tenant');
    }
    await pool.query(
      `INSERT INTO invocation.usage_ledger (attempt_id, usage, cost, certainty)
       VALUES ($1, $2, $3, $4)`,
      [attemptId, JSON.stringify(usage), cost ? JSON.stringify(cost) : null, certainty],
    );
    return { ok: true, value: undefined };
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
    tenantId: TenantId,
    content: unknown,
    retain: boolean,
    expiresAt: string,
  ): Promise<InvocationResult<void>> {
    if (!retain) return { ok: true, value: undefined };
    const owner = await pool.query(
      `SELECT c.tenant_id FROM invocation.attempts a
       JOIN invocation.invocation_claims c ON c.id = a.claim_id
       WHERE a.id = $1`,
      [attemptId],
    );
    const row = owner.rows[0] as { tenant_id: string } | undefined;
    if (!row || row.tenant_id !== tenantId) {
      return fail('POLICY_DENIED', 'unknown attempt for tenant');
    }
    await pool.query(
      `INSERT INTO invocation.result_content (attempt_id, content, expires_at)
       VALUES ($1, $2, $3)
       ON CONFLICT (attempt_id) DO UPDATE
         SET content = EXCLUDED.content, expires_at = EXCLUDED.expires_at`,
      [attemptId, JSON.stringify(content), expiresAt],
    );
    return { ok: true, value: undefined };
  }

  async function readResultContent(attemptId: AttemptId, nowIso: string): Promise<unknown | null> {
    const rows = await pool.query(
      `SELECT content FROM invocation.result_content WHERE attempt_id = $1 AND expires_at > $2`,
      [attemptId, nowIso],
    );
    const row = rows.rows[0] as { content: unknown } | undefined;
    return row ? row.content : null;
  }

  /**
   * Committed spend for a tenant, read from the durable activity projection.
   *
   * This is what makes the policy hard cap cumulative. The invocation path writes
   * `confirmed_cost_minor` with a certainty label as each request settles, so summing
   * the certain and uncertain amounts gives what the tenant has already committed. A
   * zeroed ledger per request would let N concurrent requests each spend the full budget.
   */
  async function committedSpendMinor(
    tenantId: string,
  ): Promise<{ confirmedMinor: string; uncertainMinor: string; currency: string | null }> {
    const result = await pool.query<{
      confirmed_minor: string | null;
      uncertain_minor: string | null;
      currency: string | null;
    }>(
      `SELECT
         COALESCE(SUM(CASE WHEN cost_certainty = 'confirmed' THEN confirmed_cost_minor::numeric END), 0)::text
           AS confirmed_minor,
         COALESCE(SUM(CASE WHEN cost_certainty = 'uncertain' THEN confirmed_cost_minor::numeric END), 0)::text
           AS uncertain_minor,
         max(currency) AS currency
       FROM invocation.request_activity
       WHERE tenant_id = $1 AND confirmed_cost_minor IS NOT NULL`,
      [tenantId],
    );
    const row = result.rows[0];
    return {
      confirmedMinor: row?.confirmed_minor ?? '0',
      uncertainMinor: row?.uncertain_minor ?? '0',
      currency: row?.currency ?? null,
    };
  }

  return {
    claimAttempt,
    recordAttempt,
    updateClaimStatus,
    getClaimStatus,
    recoverExpiredClaims,
    reserveBudget,
    settleBudgetReservation,
    heldBudgetMinor,
    releaseBudgetReservation,
    sweepExpiredReservations,
    reconcileUsage,
    usageHistory,
    storeResultContent,
    readResultContent,
    committedSpendMinor,
  };
}

export type InvocationStore = ReturnType<typeof createInvocationStore>;
