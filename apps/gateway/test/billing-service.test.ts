// FE027 mock-billing tests: isolated sandbox ledger, deterministic scenarios,
// idempotent duplicate handling, and proof that it cannot touch real caps.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createIdentityStore } from '../src/modules/identity/adapters/postgres.js';
import { createWorkspaceStore } from '../src/modules/identity/adapters/workspaces-postgres.js';
import { createDemoBillingStore } from '../src/modules/billing/adapters/postgres.js';
import { createBillingService } from '../src/modules/billing/application/billing.js';
import { createLimitStore } from '../src/modules/invocation/adapters/usage-postgres.js';
import { addMinor, statusForScenario } from '../src/modules/billing/public.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

const ALICE = {
  provider: 'local-test',
  subject: 'local|alice',
  email: 'alice@example.test',
  emailVerified: true,
  fullName: 'Alice',
};

describePg('demo billing', () => {
  let pool: pg.Pool;
  let aliceId: string;
  let workspaceId: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_billing');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_billing'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    const accounts = createIdentityStore(pool);
    aliceId = (await accounts.upsertAccountFromIdentity(ALICE, Date.now())).accountId;
    await pool.query(`INSERT INTO access.tenants (id) VALUES ($1) ON CONFLICT DO NOTHING`, [
      'ws_billing000001',
    ]);
    await pool.query(
      `INSERT INTO identity.workspaces (id, name, status, created_by_account_id) VALUES ($1, 'Billing WS', 'active', $2) ON CONFLICT DO NOTHING`,
      ['ws_billing000001', aliceId],
    );
    await pool.query(
      `INSERT INTO identity.memberships (id, workspace_id, account_id, role, status, joined_at)
       VALUES ('mem_billing0001', $1, $2, 'owner', 'active', now()) ON CONFLICT DO NOTHING`,
      ['ws_billing000001', aliceId],
    );
    workspaceId = 'ws_billing000001';
    await pool.query(
      `INSERT INTO billing.demo_plans (id, name, description, sort_order, demo_only)
       VALUES ('demo-free', 'Demo Free', 'Illustrative sandbox plan.', 1, TRUE) ON CONFLICT DO NOTHING`,
    );
  });

  function service(role: 'owner' | 'admin' | 'developer' | 'viewer' = 'owner') {
    const workspaceStore = createWorkspaceStore(pool);
    return createBillingService({
      store: createDemoBillingStore(pool),
      getMembership: (ws, account) =>
        workspaceStore
          .getMembership(ws, account)
          .then((m) => (m ? { role, status: m.status } : null)),
    });
  }

  it('maps scenarios deterministically and lists demo plans with a notice', async () => {
    expect(statusForScenario('success')).toBe('succeeded');
    expect(statusForScenario('declined')).toBe('declined');
    expect(statusForScenario('pending')).toBe('pending');
    expect(statusForScenario('cancelled')).toBe('cancelled');

    const svc = service();
    const plans = await svc.listPlans(aliceId, workspaceId);
    expect(plans.ok).toBe(true);
    if (!plans.ok) return;
    expect(plans.value.plans[0]?.demoOnly).toBe(true);
    expect(plans.value.notice).toContain('Demo billing');
  });

  it('credits the demo balance once for a successful duplicate checkout', async () => {
    const svc = service();
    const first = await svc.checkout(aliceId, workspaceId, {
      topUpMinor: '500',
      currency: 'USD',
      scenario: 'success',
      idempotencyKey: 'demo-key-1',
    });
    expect(first.ok).toBe(true);
    if (!first.ok) return;
    expect(first.value.credited).toBe(true);
    expect(first.value.demoBalanceMinor).toBe('500');

    // Replaying the same key does not double-credit.
    const replay = await svc.checkout(aliceId, workspaceId, {
      topUpMinor: '500',
      currency: 'USD',
      scenario: 'success',
      idempotencyKey: 'demo-key-1',
    });
    expect(replay.ok).toBe(true);
    if (!replay.ok) return;
    expect(replay.value.credited).toBe(false);
    expect(replay.value.demoBalanceMinor).toBe('500');
    expect(replay.value.payment.paymentId).toBe(first.value.payment.paymentId);
  });

  it('does not credit on declined, pending or cancelled', async () => {
    const svc = service();
    for (const scenario of ['declined', 'pending', 'cancelled'] as const) {
      const result = await svc.checkout(aliceId, workspaceId, {
        topUpMinor: '100',
        currency: 'USD',
        scenario,
        idempotencyKey: `k-${scenario}`,
      });
      expect(result.ok).toBe(true);
      if (!result.ok) continue;
      expect(result.value.credited).toBe(false);
      expect(result.value.demoBalanceMinor).toBe('0');
    }
  });

  it('never writes to real limits and cannot widen a real cap', async () => {
    const svc = service();
    await svc.checkout(aliceId, workspaceId, {
      topUpMinor: '10000',
      currency: 'USD',
      scenario: 'success',
      idempotencyKey: 'big-topup',
    });
    const balance = await createDemoBillingStore(pool).getBalance(workspaceId);
    expect(balance?.balanceMinor).toBe('10000');
    // No real limit row was created or changed by the demo ledger.
    const limits = await createLimitStore(pool).list(workspaceId);
    expect(limits).toEqual([]);
  });

  it('denies a developer or viewer from simulating a payment', async () => {
    for (const role of ['developer', 'viewer'] as const) {
      const svc = service(role);
      const result = await svc.checkout(aliceId, workspaceId, {
        topUpMinor: '100',
        currency: 'USD',
        scenario: 'success',
        idempotencyKey: `k-${role}`,
      });
      expect(result.ok).toBe(false);
      if (result.ok) continue;
      expect(result.error.code).toBe('FORBIDDEN');
    }
  });

  it('rejects an invalid scenario and a negative amount', async () => {
    const svc = service();
    const badScenario = await svc.checkout(aliceId, workspaceId, {
      topUpMinor: '100',
      currency: 'USD',
      scenario: 'charge-it' as never,
      idempotencyKey: 'k1',
    });
    expect(badScenario.ok).toBe(false);
    const negative = await svc.checkout(aliceId, workspaceId, {
      topUpMinor: '-5',
      currency: 'USD',
      scenario: 'success',
      idempotencyKey: 'k2',
    });
    expect(negative.ok).toBe(false);
  });

  it('adds minor units exactly', () => {
    expect(addMinor('0', '500')).toBe('500');
    expect(addMinor('0.25', '0.75')).toBe('1');
    expect(addMinor('1000000', '1')).toBe('1000001');
  });
});
