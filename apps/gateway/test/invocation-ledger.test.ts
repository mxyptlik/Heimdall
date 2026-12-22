// T023 acceptance: concurrent duplicates dispatch once; same-key payload
// changes conflict; expired leases recover as explicitly uncertain without
// redispatch; unknown spend is retained; opt-out content never stores.
// Requires TEST_DATABASE_URL (disposable cluster, per-file database).
import { describe, expect, it, beforeAll, beforeEach } from 'vitest';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createInvocationStore } from '../src/modules/invocation/adapters/postgres.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');
const NOW = '2026-10-01T00:00:00.000Z';

let pool: pg.Pool;

const PAYLOAD_A = 'a'.repeat(64);
const PAYLOAD_B = 'b'.repeat(64);

describePg('invocation ledger', () => {
  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_invocation');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_invocation'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
    await pool.query(
      `INSERT INTO access.tenants (id) VALUES ('ten_inv00000001') ON CONFLICT DO NOTHING`,
    );
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    await pool.query(
      `INSERT INTO access.tenants (id) VALUES ('ten_inv00000001') ON CONFLICT DO NOTHING`,
    );
  });

  it('dispatches at most one provider attempt for concurrent duplicates', async () => {
    const store = createInvocationStore(pool);
    const inputs = {
      tenantId: 'ten_inv00000001' as const,
      endpoint: '/v1/invocations',
      idempotencyKey: 'race-key',
      payloadHash: PAYLOAD_A,
      leaseOwner: 'worker',
      leaseTtlMs: 60000,
      nowIso: NOW,
    };
    const [first, second] = await Promise.all([
      store.claimAttempt(inputs),
      store.claimAttempt(inputs),
    ]);
    expect(first.ok && second.ok).toBe(true);
    if (!first.ok || !second.ok) return;
    const statuses = [first.value.status, second.value.status].sort();
    expect(statuses).toEqual(['claimed', 'duplicate']);
    expect(first.value.claimId).toBe(second.value.claimId);

    const winner = first.value.status === 'claimed' ? first.value : second.value;
    const lease = { owner: 'worker', nowIso: NOW };
    expect(
      (
        await store.recordAttempt(
          winner.claimId,
          'ten_inv00000001',
          {
            attemptId: 'att_race000001',
            ordinal: 0,
            state: 'dispatched',
          },
          lease,
        )
      ).ok,
    ).toBe(true);
    const loser = await store.recordAttempt(
      winner.claimId,
      'ten_inv00000001',
      {
        attemptId: 'att_race000002',
        ordinal: 0,
        state: 'dispatched',
      },
      lease,
    );
    expect(loser.ok).toBe(false);
    const attempts = await pool.query('SELECT count(*)::int AS n FROM invocation.attempts');
    expect((attempts.rows[0] as { n: number }).n).toBe(1);
  });

  it('scopes claims per tenant and conflicts on payload change', async () => {
    const store = createInvocationStore(pool);
    const base = {
      endpoint: '/v1/invocations',
      idempotencyKey: 'shared-key',
      payloadHash: PAYLOAD_A,
      leaseOwner: 'worker',
      leaseTtlMs: 60000,
      nowIso: NOW,
    };
    await pool.query(
      `INSERT INTO access.tenants (id) VALUES ('ten_other0000001') ON CONFLICT DO NOTHING`,
    );
    const first = await store.claimAttempt({ ...base, tenantId: 'ten_inv00000001' });
    const second = await store.claimAttempt({ ...base, tenantId: 'ten_other0000001' });
    expect(first.ok && second.ok).toBe(true);
    if (!first.ok || !second.ok) return;
    expect(first.value.status).toBe('claimed');
    expect(second.value.status).toBe('claimed');
    expect(first.value.claimId).not.toBe(second.value.claimId);

    const conflict = await store.claimAttempt({
      ...base,
      tenantId: 'ten_inv00000001',
      payloadHash: PAYLOAD_B,
    });
    expect(conflict.ok).toBe(false);
    if (conflict.ok) return;
    expect(conflict.error.code).toBe('IDEMPOTENCY_CONFLICT');

    const malformed = await store.claimAttempt({
      ...base,
      tenantId: 'ten_inv00000001',
      idempotencyKey: 'bad-hash-key',
      payloadHash: 'short',
    });
    expect(malformed.ok).toBe(false);
  });

  it('recovers expired leases as uncertain without redispatching', async () => {
    const store = createInvocationStore(pool);
    const claimed = await store.claimAttempt({
      tenantId: 'ten_inv00000001',
      endpoint: '/v1/invocations',
      idempotencyKey: 'crash-key',
      payloadHash: PAYLOAD_A,
      leaseOwner: 'crashed-worker',
      leaseTtlMs: 1,
      nowIso: '2026-01-01T00:00:00.000Z',
    });
    expect(claimed.ok).toBe(true);
    if (!claimed.ok) return;

    const live = await store.claimAttempt({
      tenantId: 'ten_inv00000001',
      endpoint: '/v1/invocations',
      idempotencyKey: 'live-key',
      payloadHash: PAYLOAD_A,
      leaseOwner: 'live-worker',
      leaseTtlMs: 3600000,
      nowIso: NOW,
    });
    expect(live.ok).toBe(true);

    const recovered = await store.recoverExpiredClaims(NOW);
    expect(recovered).toContain(claimed.value.claimId);
    expect(recovered).not.toContain(
      (live as { ok: true; value: { claimId: number } }).value.claimId,
    );
    expect(await store.getClaimStatus(claimed.value.claimId, 'ten_inv00000001')).toBe(
      'possibly_started',
    );
    const attempts = await pool.query('SELECT count(*)::int AS n FROM invocation.attempts');
    expect((attempts.rows[0] as { n: number }).n).toBe(0);
  });

  it('retains unknown spend and replays usage history in order', async () => {
    const store = createInvocationStore(pool);
    const reservation = await store.reserveBudget(
      'ten_inv00000001',
      { currency: 'USD', amount: '1.00' },
      'reserved',
    );
    await store.settleBudgetReservation(reservation, 'ten_inv00000001', 'uncertain');
    const rows = await pool.query(
      `SELECT amount, state FROM invocation.budget_reservations WHERE id = $1`,
      [reservation],
    );
    expect(rows.rows[0]).toMatchObject({ state: 'uncertain' });
    expect((rows.rows[0] as { amount: { amount: string } }).amount.amount).toBe('1.00');

    const claimed = await store.claimAttempt({
      tenantId: 'ten_inv00000001',
      endpoint: '/v1/invocations',
      idempotencyKey: 'usage-key',
      payloadHash: PAYLOAD_A,
      leaseOwner: 'worker',
      leaseTtlMs: 60000,
      nowIso: NOW,
    });
    expect(claimed.ok).toBe(true);
    if (!claimed.ok) return;
    await store.recordAttempt(
      claimed.value.claimId,
      'ten_inv00000001',
      {
        attemptId: 'att_usage000001',
        ordinal: 0,
        state: 'completed',
      },
      { owner: 'worker', nowIso: NOW },
    );
    await store.reconcileUsage(
      'att_usage000001',
      'ten_inv00000001',
      { inputTokens: 10 },
      undefined,
      'completed',
    );
    await store.reconcileUsage(
      'att_usage000001',
      'ten_inv00000001',
      { inputTokens: 10, outputTokens: 5 },
      { currency: 'USD', amount: '0.01' },
      'completed',
    );
    const history = await store.usageHistory('att_usage000001');
    expect(history).toHaveLength(2);
    expect(history[1]).toMatchObject({ inputTokens: 10, outputTokens: 5 });
  });

  it('stores result content only with explicit opt-in and TTL', async () => {
    const store = createInvocationStore(pool);
    const claimed = await store.claimAttempt({
      tenantId: 'ten_inv00000001',
      endpoint: '/v1/invocations',
      idempotencyKey: 'content-key',
      payloadHash: PAYLOAD_A,
      leaseOwner: 'worker',
      leaseTtlMs: 60000,
      nowIso: NOW,
    });
    expect(claimed.ok).toBe(true);
    if (!claimed.ok) return;
    await store.recordAttempt(
      claimed.value.claimId,
      'ten_inv00000001',
      {
        attemptId: 'att_content00001',
        ordinal: 0,
        state: 'completed',
      },
      { owner: 'worker', nowIso: NOW },
    );

    await store.storeResultContent(
      'att_content00001',
      'ten_inv00000001',
      { text: 'cached' },
      false,
      NOW,
    );
    expect(await store.readResultContent('att_content00001', NOW)).toBeNull();

    await store.storeResultContent(
      'att_content00001',
      'ten_inv00000001',
      { text: 'cached' },
      true,
      '2027-01-01T00:00:00.000Z',
    );
    expect(await store.readResultContent('att_content00001', NOW)).toEqual({ text: 'cached' });
    expect(
      await store.readResultContent('att_content00001', '2028-01-01T00:00:00.000Z'),
    ).toBeNull();
  });

  it('fences writes by tenant, lease, claim state, and transition', async () => {
    const store = createInvocationStore(pool);
    await pool.query(
      `INSERT INTO access.tenants (id) VALUES ('ten_fence0000001') ON CONFLICT DO NOTHING`,
    );
    const claimed = await store.claimAttempt({
      tenantId: 'ten_inv00000001',
      endpoint: '/v1/invocations',
      idempotencyKey: 'fence-key',
      payloadHash: PAYLOAD_A,
      leaseOwner: 'worker',
      leaseTtlMs: 60000,
      nowIso: NOW,
    });
    expect(claimed.ok).toBe(true);
    if (!claimed.ok) return;
    const live = { owner: 'worker', nowIso: NOW };

    const foreign = await store.recordAttempt(
      claimed.value.claimId,
      'ten_fence0000001',
      { attemptId: 'att_fence000001', ordinal: 0, state: 'dispatched' },
      live,
    );
    expect(foreign.ok).toBe(false);

    const stale = await store.recordAttempt(
      claimed.value.claimId,
      'ten_inv00000001',
      { attemptId: 'att_fence000002', ordinal: 0, state: 'dispatched' },
      { owner: 'other-worker', nowIso: NOW },
    );
    expect(stale.ok).toBe(false);

    const expiredClaim = await store.claimAttempt({
      tenantId: 'ten_inv00000001',
      endpoint: '/v1/invocations',
      idempotencyKey: 'fence-expired',
      payloadHash: PAYLOAD_A,
      leaseOwner: 'worker',
      leaseTtlMs: 1,
      nowIso: '2026-01-01T00:00:00.000Z',
    });
    expect(expiredClaim.ok).toBe(true);
    if (!expiredClaim.ok) return;
    const expired = await store.recordAttempt(
      expiredClaim.value.claimId,
      'ten_inv00000001',
      { attemptId: 'att_fence000005', ordinal: 0, state: 'dispatched' },
      live,
    );
    expect(expired.ok).toBe(false);

    const valid = await store.recordAttempt(
      claimed.value.claimId,
      'ten_inv00000001',
      { attemptId: 'att_fence000003', ordinal: 0, state: 'dispatched' },
      live,
    );
    expect(valid.ok).toBe(true);

    expect(
      (await store.updateClaimStatus(claimed.value.claimId, 'ten_inv00000001', 'completed')).ok,
    ).toBe(true);
    const closed = await store.recordAttempt(
      claimed.value.claimId,
      'ten_inv00000001',
      { attemptId: 'att_fence000004', ordinal: 1, state: 'dispatched' },
      live,
    );
    expect(closed.ok).toBe(false);

    const reopened = await store.updateClaimStatus(
      claimed.value.claimId,
      'ten_inv00000001',
      'claimed',
    );
    expect(reopened.ok).toBe(false);

    const foreignSettle = await store.settleBudgetReservation(1, 'ten_fence0000001', 'confirmed');
    expect(foreignSettle.ok).toBe(false);

    const foreignUsage = await store.reconcileUsage(
      'att_fence000003',
      'ten_fence0000001',
      {},
      undefined,
      'completed',
    );
    expect(foreignUsage.ok).toBe(false);
  });
});
