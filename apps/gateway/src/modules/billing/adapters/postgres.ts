// Demo-billing store (FE027). The demo ledger lives in its own `billing` schema
// and is never joined to real budgets or limits.
import type pg from 'pg';
import {
  addMinor,
  creditsBalance,
  newPaymentId,
  type DemoPayment,
  type DemoPlan,
  type DemoScenario,
  statusForScenario,
} from '../domain/demo.js';
export interface DemoBalance {
  readonly balanceMinor: string;
  readonly currency: string;
}

export interface CheckoutInput {
  readonly workspaceId: string;
  readonly kind: 'top-up' | 'subscription';
  readonly amountMinor: string;
  readonly currency: string;
  readonly scenario: DemoScenario;
  readonly planId?: string | null;
  readonly idempotencyKey: string;
}

export interface CheckoutResult {
  readonly payment: DemoPayment;
  readonly balanceMinor: string;
  readonly currency: string;
  readonly credited: boolean;
  /** True when an existing payment was replayed for the same idempotency key. */
  readonly replayed: boolean;
}

export interface DemoBillingStore {
  listPlans(): Promise<DemoPlan[]>;
  getBalance(workspaceId: string): Promise<DemoBalance | null>;
  listPayments(workspaceId: string, limit: number): Promise<DemoPayment[]>;
  checkout(input: CheckoutInput): Promise<CheckoutResult>;
}

function mapPayment(row: Record<string, unknown>): DemoPayment {
  return {
    paymentId: row['id'] as string,
    kind: row['kind'] as DemoPayment['kind'],
    amountMinor: row['amount_minor'] as string,
    currency: row['currency'] as string,
    status: row['status'] as DemoPayment['status'],
    createdAt: row['created_at'] as Date,
    demoOnly: true,
    idempotencyKey: (row['idempotency_key'] as string | null) ?? null,
  };
}

export function createDemoBillingStore(pool: pg.Pool): DemoBillingStore {
  return {
    async listPlans() {
      const result = await pool.query(
        `SELECT id, name, description FROM billing.demo_plans ORDER BY sort_order ASC, id ASC`,
      );
      return result.rows.map((row) => {
        const typed = row as Record<string, unknown>;
        return {
          planId: typed['id'] as string,
          name: typed['name'] as string,
          description: typed['description'] as string,
          demoOnly: true as const,
        };
      });
    },

    async getBalance(workspaceId) {
      const result = await pool.query(
        `SELECT balance_minor, currency FROM billing.demo_balances WHERE tenant_id = $1`,
        [workspaceId],
      );
      const row = result.rows[0] as { balance_minor: string; currency: string } | undefined;
      return row ? { balanceMinor: row.balance_minor, currency: row.currency } : null;
    },

    async listPayments(workspaceId, limit) {
      const result = await pool.query(
        `SELECT * FROM billing.demo_payments WHERE tenant_id = $1 ORDER BY created_at DESC, id DESC LIMIT ${Math.max(1, Math.min(200, limit))}`,
        [workspaceId],
      );
      return result.rows.map((row) => mapPayment(row as Record<string, unknown>));
    },

    async checkout(input) {
      const client = await pool.connect();
      try {
        await client.query('BEGIN');
        // Serialize per workspace so a duplicate key cannot double-credit.
        await client.query(`SELECT pg_advisory_xact_lock(hashtext($1))`, [
          `demo:${input.workspaceId}`,
        ]);
        const existing = await client.query(
          `SELECT * FROM billing.demo_payments WHERE tenant_id = $1 AND idempotency_key = $2`,
          [input.workspaceId, input.idempotencyKey],
        );
        if (existing.rows[0]) {
          const payment = mapPayment(existing.rows[0] as Record<string, unknown>);
          const balance = await client.query(
            `SELECT balance_minor, currency FROM billing.demo_balances WHERE tenant_id = $1`,
            [input.workspaceId],
          );
          const row = balance.rows[0] as { balance_minor: string; currency: string } | undefined;
          await client.query('COMMIT');
          return {
            payment,
            balanceMinor: row?.balance_minor ?? '0',
            currency: row?.currency ?? input.currency,
            credited: false,
            replayed: true,
          };
        }

        const status = statusForScenario(input.scenario);
        const paymentId = newPaymentId();
        const inserted = await client.query(
          `INSERT INTO billing.demo_payments
             (id, tenant_id, kind, amount_minor, currency, status, scenario, demo_only, idempotency_key)
           VALUES ($1, $2, $3, $4, $5, $6, $7, TRUE, $8)
           RETURNING *`,
          [
            paymentId,
            input.workspaceId,
            input.kind,
            input.amountMinor,
            input.currency,
            status,
            input.scenario,
            input.idempotencyKey,
          ],
        );

        let balanceMinor = '0';
        const credited = creditsBalance(status) && input.kind === 'top-up';
        if (credited) {
          // Demo credit only: this row is never read by real budget admission.
          const upserted = await client.query(
            `INSERT INTO billing.demo_balances (tenant_id, balance_minor, currency, updated_at)
             VALUES ($1, $2, $3, now())
             ON CONFLICT (tenant_id) DO UPDATE
               SET balance_minor = $2, currency = $3, updated_at = now()
             RETURNING balance_minor`,
            [input.workspaceId, '0', input.currency],
          );
          const current = (upserted.rows[0] as { balance_minor: string }).balance_minor;
          const next = addMinor(current, input.amountMinor);
          const updated = await client.query(
            `UPDATE billing.demo_balances SET balance_minor = $2, updated_at = now()
              WHERE tenant_id = $1 RETURNING balance_minor`,
            [input.workspaceId, next],
          );
          balanceMinor = (updated.rows[0] as { balance_minor: string }).balance_minor;
        } else {
          const balance = await client.query(
            `SELECT balance_minor FROM billing.demo_balances WHERE tenant_id = $1`,
            [input.workspaceId],
          );
          balanceMinor =
            (balance.rows[0] as { balance_minor: string } | undefined)?.balance_minor ?? '0';
        }
        await client.query('COMMIT');
        return {
          payment: mapPayment(inserted.rows[0] as Record<string, unknown>),
          balanceMinor,
          currency: input.currency,
          credited,
          replayed: false,
        };
      } catch (error) {
        await client.query('ROLLBACK').catch(() => undefined);
        throw error;
      } finally {
        client.release();
      }
    },
  };
}
