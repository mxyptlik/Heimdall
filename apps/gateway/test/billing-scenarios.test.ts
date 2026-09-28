// FE058: the mock-checkout scenario matrix. Every outcome is deterministic and
// every one is proven not to touch real spend authority. This is the billing half
// of the end-to-end card; the request half lives in journey-e2e.test.ts.
//
// The claims under test:
//   - each scenario maps to exactly one status, with no randomness and no processor;
//   - only a success credits the demo balance;
//   - a duplicate submission with the same idempotency key does not double-credit;
//   - a declined/pending/cancelled outcome never credits;
//   - the demo ledger cannot change the real limit or budget authority.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createDemoBillingStore } from '../src/modules/billing/adapters/postgres.js';
import { createBillingService } from '../src/modules/billing/application/billing.js';
import { createLimitStore } from '../src/modules/invocation/adapters/usage-postgres.js';
import {
  creditsBalance,
  statusForScenario,
  type DemoScenario,
} from '../src/modules/billing/public.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

const WS = 'ws_billmatrix000001';
const ACCOUNT = 'acc_billmatrix00001';
const SCENARIOS: readonly DemoScenario[] = ['success', 'declined', 'pending', 'cancelled'];

describePg('mock checkout scenario matrix (FE058)', () => {
  let pool: pg.Pool;
  let service: ReturnType<typeof createBillingService>;
  let role: 'owner' | 'admin' | 'developer' | 'viewer' | null;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_billmatrix');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_billmatrix'), 4);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    await pool.query(
      `INSERT INTO identity.accounts (id, primary_email, email_verified_at, full_name, display_name, status)
       VALUES ($1,'owner@example.test',now(),'Owner','Owner','active') ON CONFLICT (id) DO NOTHING`,
      [ACCOUNT],
    );
    await pool.query(
      `INSERT INTO identity.workspaces (id, name) VALUES ($1,'Billing') ON CONFLICT (id) DO NOTHING`,
      [WS],
    );
    // The demo billing tables reference access.tenants, provisioned on first key.
    await pool.query(`INSERT INTO access.tenants (id) VALUES ($1) ON CONFLICT (id) DO NOTHING`, [
      WS,
    ]);
    role = 'owner';
    service = createBillingService({
      store: createDemoBillingStore(pool),
      getMembership: async (workspaceId, accountId) =>
        workspaceId === WS && accountId === ACCOUNT && role !== null
          ? { role, status: 'active' }
          : null,
    });
  });

  it('maps every scenario to exactly one deterministic status', () => {
    expect(statusForScenario('success')).toBe('succeeded');
    expect(statusForScenario('declined')).toBe('declined');
    expect(statusForScenario('pending')).toBe('pending');
    expect(statusForScenario('cancelled')).toBe('cancelled');
    // Only a success credits.
    expect(creditsBalance('succeeded')).toBe(true);
    for (const status of ['declined', 'pending', 'cancelled'] as const) {
      expect(creditsBalance(status)).toBe(false);
    }
  });

  it('credits the demo balance only on success', async () => {
    for (const scenario of SCENARIOS) {
      const result = await service.checkout(ACCOUNT, WS, {
        topUpMinor: '1000',
        currency: 'USD',
        scenario,
        idempotencyKey: `topup-${scenario}`,
      });
      expect(result.ok, scenario).toBe(true);
      if (!result.ok) continue;
      expect(result.value.payment.status, scenario).toBe(statusForScenario(scenario));
      expect(result.value.credited, scenario).toBe(scenario === 'success');
      // The response always says plainly that this is a demonstration.
      expect(result.value.notice.toLowerCase(), scenario).toContain('demo');
    }
  });

  it('does not double-credit a duplicate submission', async () => {
    const first = await service.checkout(ACCOUNT, WS, {
      topUpMinor: '2500',
      currency: 'USD',
      scenario: 'success',
      idempotencyKey: 'dupe-1',
    });
    expect(first.ok).toBe(true);
    const afterFirst = first.ok ? first.value.demoBalanceMinor : null;

    const second = await service.checkout(ACCOUNT, WS, {
      topUpMinor: '2500',
      currency: 'USD',
      scenario: 'success',
      idempotencyKey: 'dupe-1',
    });
    expect(second.ok).toBe(true);
    if (!second.ok || afterFirst === null) return;
    // The balance is identical: a repeated submission resolved to the same payment.
    expect(second.value.demoBalanceMinor).toBe(afterFirst);
    const count = await pool.query(`SELECT count(*)::int AS n FROM billing.demo_payments`);
    expect((count.rows[0] as { n: number }).n).toBe(1);
  });

  it('records every scenario as a durable demo payment', async () => {
    for (const scenario of SCENARIOS) {
      await service.checkout(ACCOUNT, WS, {
        topUpMinor: '100',
        currency: 'USD',
        scenario,
        idempotencyKey: `record-${scenario}`,
      });
    }
    const listed = await service.listPayments(ACCOUNT, WS);
    expect(listed.ok).toBe(true);
    if (!listed.ok) return;
    const statuses = listed.value.payments.map((payment) => payment.status).sort();
    expect(statuses).toEqual(['cancelled', 'declined', 'pending', 'succeeded']);
  });

  it('refuses a non-member and a viewer-only role, so a demo cannot be raised by an outsider', async () => {
    role = null;
    const outsider = await service.checkout(ACCOUNT, WS, {
      topUpMinor: '100',
      currency: 'USD',
      scenario: 'success',
      idempotencyKey: 'outsider-1',
    });
    expect(outsider.ok).toBe(false);

    role = 'viewer';
    const viewer = await service.checkout(ACCOUNT, WS, {
      topUpMinor: '100',
      currency: 'USD',
      scenario: 'success',
      idempotencyKey: 'viewer-1',
    });
    expect(viewer.ok).toBe(false);
  });

  it('cannot change real spend authority', async () => {
    // A workspace has a real limit row (seeded on provisioning). Take a large demo
    // payment and show the real ceiling is byte-for-byte unchanged.
    const limits = createLimitStore(pool);
    await pool.query(
      `INSERT INTO access.limits (id, tenant_id, kind, scope, scope_id, amount_minor, currency)
       VALUES ('lim_isolation0000001', $1, 'hard-cap', 'workspace', $1, '5000', 'USD')
       ON CONFLICT (id) DO NOTHING`,
      [WS],
    );
    const before = await limits.list(WS);
    expect(before.length).toBeGreaterThan(0);
    const beforeMinor = before[0]?.amountMinor;

    const accepted = await service.checkout(ACCOUNT, WS, {
      topUpMinor: '999999',
      currency: 'USD',
      scenario: 'success',
      idempotencyKey: 'isolation-1',
    });
    expect(accepted.ok).toBe(true);

    const after = await limits.list(WS);
    // The real spend ceiling is unchanged: a demo payment grants no real
    // purchasing power.
    const afterMinor = after[0]?.amountMinor;
    expect(afterMinor).toBe(beforeMinor);

    // And no real reservation row exists because of it.
    const reservations = await pool.query(`SELECT count(*)::int AS n FROM testing.reservations`);
    expect((reservations.rows[0] as { n: number }).n).toBe(0);
  });
});
