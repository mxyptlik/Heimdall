// Paid-test budget PostgreSQL adapter (FE073). Storage lives here, not in the
// domain: the domain owns the exact-decimal arithmetic and the admission rule.
import type pg from 'pg';
import {
  admitPaidCall,
  fromScaledNanos,
  normalizeDecimal,
  toScaledNanos,
  type BudgetCategory,
  type BudgetState,
} from '../domain/budget.js';
export interface TestBudgetStore {
  state(): Promise<BudgetState>;
  /** Atomic reserve-or-refuse under concurrency. */
  reserve(input: {
    amountMinor: string;
    category: BudgetCategory;
    owner: string;
    detail?: string;
  }): Promise<
    | { ok: true; reservationId: string; remainingMinor: string }
    | { ok: false; reason: string; remainingMinor: string }
  >;
  settle(input: {
    reservationId: string;
    outcome: 'confirmed' | 'uncertain' | 'released';
    /** Confirmed spend when the caller knows it; absent keeps the reservation. */
    actualMinor?: string;
  }): Promise<void>;
  spend(): Promise<{
    spentMinor: string;
    outstandingMinor: string;
    capMinor: string;
    currency: string;
  }>;
  setCap(input: { actor: string; newCapMinor: string; reason: string }): Promise<void>;
}

/**
 * PostgreSQL-backed budget store. `reserve` serializes on a row lock so the
 * aggregate cap holds across replicas: it reads confirmed spend and outstanding
 * reservations inside one transaction and inserts the reservation only if the
 * total would stay within the cap. This is the concurrency-critical path.
 */
export function createTestBudgetStore(pool: import('pg').Pool): TestBudgetStore {
  async function snapshot(client: import('pg').PoolClient): Promise<{
    currency: string;
    capMinor: string;
    spentMinor: string;
    outstandingMinor: string;
  }> {
    const budget = await client.query(
      `SELECT currency, cap_minor, spent_minor FROM testing.budget WHERE id = 'default'`,
    );
    const row = budget.rows[0] as
      | { currency: string; cap_minor: string; spent_minor: string }
      | undefined;
    if (!row) throw new Error('testing budget is not initialised');
    const outstanding = await client.query(
      `SELECT COALESCE(sum(NULLIF(amount_minor, '')::numeric), 0) AS total
         FROM testing.reservations WHERE state IN ('reserved', 'uncertain')`,
    );
    const total = (outstanding.rows[0] as { total: string | number }).total;
    const asString = String(typeof total === 'number' ? total : Number(total));
    return {
      currency: row.currency,
      capMinor: normalizeDecimal(row.cap_minor),
      spentMinor: normalizeDecimal(row.spent_minor),
      outstandingMinor: normalizeDecimal(asString),
    };
  }

  return {
    async state() {
      const client = await pool.connect();
      try {
        return await snapshot(client);
      } finally {
        client.release();
      }
    },

    async reserve(input) {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        // Serialize all reservations; the cap is a global invariant.
        await client.query(`SELECT id FROM testing.budget WHERE id = 'default' FOR UPDATE`);
        const current = await snapshot(client);
        const verdict = admitPaidCall(current, input.amountMinor);
        if (!verdict.allowed) {
          await client.query('ROLLBACK');
          return { ok: false, reason: verdict.reason, remainingMinor: verdict.remainingMinor };
        }
        const id = `res_${Math.random().toString(36).slice(2, 12)}`;
        await client.query(
          `INSERT INTO testing.reservations (id, category, amount_minor, state, owner, detail)
           VALUES ($1, $2, $3, 'reserved', $4, $5)`,
          [id, input.category, input.amountMinor, input.owner, input.detail ?? null],
        );
        await client.query('COMMIT');
        return { ok: true, reservationId: id, remainingMinor: verdict.remainingMinor };
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },

    async settle(input) {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        await client.query(`SELECT id FROM testing.budget WHERE id = 'default' FOR UPDATE`);
        const existing = await client.query(
          `SELECT amount_minor, state FROM testing.reservations WHERE id = $1`,
          [input.reservationId],
        );
        const row = existing.rows[0] as { amount_minor: string; state: string } | undefined;
        if (!row || row.state !== 'reserved') {
          await client.query('ROLLBACK');
          return;
        }
        if (input.outcome === 'released') {
          await client.query(
            `UPDATE testing.reservations SET state = 'released', settled_at = now() WHERE id = $1`,
            [input.reservationId],
          );
        } else if (input.outcome === 'uncertain') {
          // Keep the amount outstanding: the charge may have happened.
          await client.query(
            `UPDATE testing.reservations SET state = 'uncertain', settled_at = now() WHERE id = $1`,
            [input.reservationId],
          );
        } else {
          const actual = input.actualMinor ?? row.amount_minor;
          const spend = toScaledNanos(actual);
          if (spend === null) throw new Error('confirmed amount must be an exact decimal');
          await client.query(
            `UPDATE testing.reservations SET state = 'confirmed', amount_minor = $2, settled_at = now() WHERE id = $1`,
            [input.reservationId, actual],
          );
          await client.query(
            `UPDATE testing.budget
                SET spent_minor = (spent_minor::numeric + $1::numeric)::text, updated_at = now()
              WHERE id = 'default'`,
            [actual],
          );
        }
        await client.query('COMMIT');
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },

    async spend() {
      const client = await pool.connect();
      try {
        const current = await snapshot(client);
        return {
          spentMinor: current.spentMinor,
          outstandingMinor: current.outstandingMinor,
          capMinor: current.capMinor,
          currency: current.currency,
        };
      } finally {
        client.release();
      }
    },

    async setCap(input) {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        await client.query(`SELECT id FROM testing.budget WHERE id = 'default' FOR UPDATE`);
        const current = await snapshot(client);
        if (toScaledNanos(input.newCapMinor) === null) {
          throw new Error('cap must be an exact decimal');
        }
        // Cumulative spend is never reset by a cap change.
        await client.query(
          `UPDATE testing.budget SET cap_minor = $1, updated_at = now() WHERE id = 'default'`,
          [input.newCapMinor],
        );
        await client.query(
          `INSERT INTO testing.budget_audit (action, old_cap_minor, new_cap_minor, reason, actor)
           VALUES ('set-cap', $1, $2, $3, $4)`,
          [current.capMinor, input.newCapMinor, input.reason, input.actor],
        );
        await client.query('COMMIT');
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },
  };
}
