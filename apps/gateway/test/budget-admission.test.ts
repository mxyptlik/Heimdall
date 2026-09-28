// R-13: durable budget admission. The coordinator enforces the cap in the pure
// domain, but a durable reservation previously inserted without re-checking it, so
// two concurrent callers could both observe headroom and both reserve. These tests
// prove the cap-aware reservation is atomic and uses exact decimal arithmetic.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createInvocationStore } from '../src/modules/invocation/adapters/postgres.js';
import { databaseUrlFor, recreateDatabase } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

const TENANT = 'ten_budgetcap000001';

describePg('durable budget admission (R-13)', () => {
  let pool: pg.Pool;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_budgetcap');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_budgetcap'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await pool.query(`DELETE FROM invocation.budget_reservations WHERE tenant_id = $1`, [TENANT]);
    await pool.query(`INSERT INTO access.tenants (id) VALUES ($1) ON CONFLICT (id) DO NOTHING`, [
      TENANT,
    ]);
  });

  it('reserves while within the cap and refuses the reservation that would exceed it', async () => {
    const store = createInvocationStore(pool);
    const cap = { currency: 'USD', amount: '10.00' } as const;
    await store.reserveBudget(TENANT, { currency: 'USD', amount: '6.00' }, 'reserved', cap);
    await store.reserveBudget(TENANT, { currency: 'USD', amount: '3.00' }, 'reserved', cap);
    // 9.00 held of a 10.00 cap; a 2.00 reservation would exceed it.
    await expect(
      store.reserveBudget(TENANT, { currency: 'USD', amount: '2.00' }, 'reserved', cap),
    ).rejects.toThrow(/BUDGET_EXCEEDED/);
    // Exactly filling the cap is allowed.
    await store.reserveBudget(TENANT, { currency: 'USD', amount: '1.00' }, 'reserved', cap);
    const rows = await pool.query(
      `SELECT count(*)::int AS n FROM invocation.budget_reservations WHERE tenant_id = $1`,
      [TENANT],
    );
    expect((rows.rows[0] as { n: number }).n).toBe(3);
  });

  it('holds the cap when many reservations race concurrently', async () => {
    const store = createInvocationStore(pool);
    const cap = { currency: 'USD', amount: '10.00' } as const;
    // Twenty concurrent 1.00 reservations against a 10.00 cap: at most ten may
    // succeed. Without the atomic guard, all twenty would insert.
    const attempts = Array.from({ length: 20 }, () =>
      store
        .reserveBudget(TENANT, { currency: 'USD', amount: '1.00' }, 'reserved', cap)
        .then(() => 'ok' as const)
        .catch((error: unknown) =>
          error instanceof Error && /BUDGET_EXCEEDED/.test(error.message)
            ? ('refused' as const)
            : ('other' as const),
        ),
    );
    const results = await Promise.all(attempts);
    const accepted = results.filter((r) => r === 'ok').length;
    const refused = results.filter((r) => r === 'refused').length;
    expect(accepted).toBe(10);
    expect(refused).toBe(10);

    const held = await pool.query(
      `SELECT COALESCE(SUM((amount->>'amount')::numeric), 0)::text AS held
         FROM invocation.budget_reservations WHERE tenant_id = $1`,
      [TENANT],
    );
    expect((held.rows[0] as { held: string }).held).toBe('10.00');
  });

  it('refuses a currency that does not match the cap', async () => {
    const store = createInvocationStore(pool);
    await expect(
      store.reserveBudget(TENANT, { currency: 'EUR', amount: '1.00' }, 'reserved', {
        currency: 'USD',
        amount: '10.00',
      }),
    ).rejects.toThrow(/INVALID_REQUEST/);
  });

  it('keeps the historical uncapped insert working for callers that pass no cap', async () => {
    const store = createInvocationStore(pool);
    const id = await store.reserveBudget(TENANT, { currency: 'USD', amount: '999.00' }, 'reserved');
    // A BIGINT identity comes back as a string from the driver.
    expect(Number(id)).toBeGreaterThan(0);
  });

  it('counts a settled reservation toward the cap so spend is not forgotten', async () => {
    const store = createInvocationStore(pool);
    const cap = { currency: 'USD', amount: '5.00' } as const;
    const id = await store.reserveBudget(
      TENANT,
      { currency: 'USD', amount: '4.00' },
      'reserved',
      cap,
    );
    // A confirmed reservation is real spend and must keep counting.
    await store.settleBudgetReservation(id, TENANT, 'confirmed');
    await expect(
      store.reserveBudget(TENANT, { currency: 'USD', amount: '2.00' }, 'reserved', cap),
    ).rejects.toThrow(/BUDGET_EXCEEDED/);
  });
});
