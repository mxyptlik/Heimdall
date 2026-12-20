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
    // Activity rows are the durable committed-spend record, so they must be cleared
    // between tests or one test's spend leaks into the next one's totals.
    await pool.query(`DELETE FROM invocation.request_activity WHERE tenant_id IN ($1, $2)`, [
      TENANT,
      'ten_budgetcap000002',
    ]);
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

  it('counts only unexpired reservations as held, so a leaked one cannot consume budget forever', async () => {
    const store = createInvocationStore(pool);
    const cap = { currency: 'USD', amount: '100.00' } as const;
    const soon = () => new Date(Date.now() + 60_000).toISOString();
    const lapsed = () => new Date(Date.now() - 60_000).toISOString();

    await store.reserveBudget(
      TENANT,
      { currency: 'USD', amount: '10.00' },
      'reserved',
      cap,
      soon(),
    );
    await store.reserveBudget(
      TENANT,
      { currency: 'USD', amount: '25.00' },
      'reserved',
      cap,
      lapsed(),
    );

    const held = await store.heldBudgetMinor(TENANT, 'USD');
    expect(held.amount).toBe('10.00');
    expect(held.count).toBe(1);

    // The lapsed row is excluded from the cap comparison too, not merely from this read:
    // 10 + 85 = 95 only fits because the lapsed 25 is not counted.
    await store.reserveBudget(
      TENANT,
      { currency: 'USD', amount: '85.00' },
      'reserved',
      cap,
      soon(),
    );
    await expect(
      store.reserveBudget(TENANT, { currency: 'USD', amount: '6.00' }, 'reserved', cap, soon()),
    ).rejects.toThrow(/BUDGET_EXCEEDED/);
  });

  it('releases a reservation, and refuses to release one belonging to another tenant', async () => {
    const store = createInvocationStore(pool);
    const cap = { currency: 'USD', amount: '100.00' } as const;
    const soon = () => new Date(Date.now() + 60_000).toISOString();

    const id = await store.reserveBudget(
      TENANT,
      { currency: 'USD', amount: '90.00' },
      'reserved',
      cap,
      soon(),
    );
    expect((await store.heldBudgetMinor(TENANT, 'USD')).amount).toBe('90.00');

    expect((await store.releaseBudgetReservation(id, TENANT)).ok).toBe(true);
    expect((await store.heldBudgetMinor(TENANT, 'USD')).amount).toBe('0');

    const other = 'ten_budgetcap000002';
    const mine = await store.reserveBudget(
      TENANT,
      { currency: 'USD', amount: '1.00' },
      'reserved',
      cap,
      soon(),
    );
    expect((await store.releaseBudgetReservation(mine, other)).ok).toBe(false);
    // A refused release must not have removed it.
    expect((await store.heldBudgetMinor(TENANT, 'USD')).amount).toBe('1.00');
  });

  it('scopes the held sum to the cap’s currency rather than summing across currencies', async () => {
    const store = createInvocationStore(pool);
    const usdCap = { currency: 'USD', amount: '100.00' } as const;
    const soon = () => new Date(Date.now() + 60_000).toISOString();

    // A EUR reservation against a USD cap. Summing it into the USD headroom would charge
    // the tenant's dollar budget for a euro commitment.
    await store.reserveBudget(
      TENANT,
      { currency: 'EUR', amount: '90.00' },
      'reserved',
      { currency: 'EUR', amount: '100.00' },
      soon(),
    );
    expect((await store.heldBudgetMinor(TENANT, 'USD')).amount).toBe('0');
    expect((await store.heldBudgetMinor(TENANT, 'EUR')).amount).toBe('90.00');

    // 95 USD fits under a 100 USD cap because the EUR 90 is not counted.
    await store.reserveBudget(
      TENANT,
      { currency: 'USD', amount: '95.00' },
      'reserved',
      usdCap,
      soon(),
    );
    await expect(
      store.reserveBudget(TENANT, { currency: 'USD', amount: '6.00' }, 'reserved', usdCap, soon()),
    ).rejects.toThrow(/BUDGET_EXCEEDED/);
  });

  it('sweeps lapsed reservations and leaves live ones holding', async () => {
    const store = createInvocationStore(pool);
    const cap = { currency: 'USD', amount: '100.00' } as const;

    await store.reserveBudget(
      TENANT,
      { currency: 'USD', amount: '5.00' },
      'reserved',
      cap,
      new Date(Date.now() - 1000).toISOString(),
    );
    await store.reserveBudget(
      TENANT,
      { currency: 'USD', amount: '7.00' },
      'reserved',
      cap,
      new Date(Date.now() - 2000).toISOString(),
    );
    await store.reserveBudget(
      TENANT,
      { currency: 'USD', amount: '9.00' },
      'reserved',
      cap,
      new Date(Date.now() + 60_000).toISOString(),
    );

    expect(await store.sweepExpiredReservations()).toBeGreaterThanOrEqual(2);
    expect((await store.heldBudgetMinor(TENANT, 'USD')).amount).toBe('9.00');
  });

  it('refuses a negative or zero reservation that would defeat the cap', async () => {
    const store = createInvocationStore(pool);
    const cap = { currency: 'USD', amount: '10.00' } as const;
    // The Money pattern permits a leading minus, so a negative reservation is
    // contract-legal — and would reduce the held sum, letting later reservations
    // cross the cap. It must be refused before the comparison runs.
    await expect(
      store.reserveBudget(TENANT, { currency: 'USD', amount: '-100.00' }, 'reserved', cap),
    ).rejects.toThrow(/INVALID_REQUEST/);
    await expect(
      store.reserveBudget(TENANT, { currency: 'USD', amount: '0' }, 'reserved', cap),
    ).rejects.toThrow(/INVALID_REQUEST/);
    const rows = await pool.query(
      `SELECT count(*)::int AS n FROM invocation.budget_reservations WHERE tenant_id = $1`,
      [TENANT],
    );
    expect((rows.rows[0] as { n: number }).n).toBe(0);
  });

  it('reports committed spend so the cap can be enforced cumulatively', async () => {
    const store = createInvocationStore(pool);
    // Nothing committed yet.
    const empty = await store.committedSpendMinor(TENANT);
    expect(empty.confirmedMinor).toBe('0');
    expect(empty.uncertainMinor).toBe('0');

    // The invocation path records cost on the activity row as each request settles,
    // which is the durable record the cap must be seeded from. Without this the
    // ledger starts at zero on every request and N concurrent requests can each
    // spend the full budget.
    await pool.query(
      `INSERT INTO invocation.request_activity
         (id, tenant_id, status, cost_certainty, confirmed_cost_minor, currency)
       VALUES
         ('req_spend0000000001', $1, 'completed', 'confirmed', '3.50', 'USD'),
         ('req_spend0000000002', $1, 'uncertain', 'uncertain', '1.25', 'USD'),
         ('req_spend0000000003', $1, 'completed', 'estimated', '9.99', 'USD')`,
      [TENANT],
    );

    const totals = await store.committedSpendMinor(TENANT);
    // Confirmed and uncertain count; an estimate does not, because it was never
    // charged.
    expect(totals.confirmedMinor).toBe('3.50');
    expect(totals.uncertainMinor).toBe('1.25');
  });

  it('scopes committed spend to the tenant it is asked about', async () => {
    const store = createInvocationStore(pool);
    const other = 'ten_budgetcap000002';
    await pool.query(`INSERT INTO access.tenants (id) VALUES ($1) ON CONFLICT (id) DO NOTHING`, [
      other,
    ]);
    await pool.query(
      `INSERT INTO invocation.request_activity
         (id, tenant_id, status, cost_certainty, confirmed_cost_minor, currency)
       VALUES ('req_spend0000000004', $1, 'completed', 'confirmed', '7.00', 'USD')`,
      [TENANT],
    );
    expect((await store.committedSpendMinor(TENANT)).confirmedMinor).toBe('7.00');
    expect((await store.committedSpendMinor(other)).confirmedMinor).toBe('0');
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
