// FE073 paid-test budget: one aggregate USD 2 cap across every paid call, exact
// arithmetic, concurrency, retry accounting, uncertain-charge retention and a
// never-silently-reset cumulative spend.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import {
  admitPaidCall,
  createTestBudgetService,
  createTestBudgetStore,
  fromScaledNanos,
  toScaledNanos,
} from '../src/modules/testing/public.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

describe('budget arithmetic (pure)', () => {
  it('parses and renders exact decimals without float error', () => {
    expect(toScaledNanos('0.01')).toBe(10_000_000n);
    expect(toScaledNanos('2.00')).toBe(2_000_000_000n);
    expect(fromScaledNanos(2_000_000_000n)).toBe('2');
    expect(fromScaledNanos(10_000_000n)).toBe('0.01');
  });

  it('admits within the cap and refuses beyond it, counting outstanding reservations', () => {
    const state = {
      currency: 'USD',
      capMinor: '2.00',
      spentMinor: '0.50',
      outstandingMinor: '0.30',
    };
    expect(admitPaidCall(state, '1.00').allowed).toBe(true);
    const refused = admitPaidCall(state, '1.50');
    expect(refused.allowed).toBe(false);
    expect(refused.reason).toContain('aggregate test budget');
    expect(refused.remainingMinor).toBe('1.2');
  });

  it('never treats an unknown or unparseable amount as free', () => {
    const state = { currency: 'USD', capMinor: '2.00', spentMinor: '0', outstandingMinor: '0' };
    expect(admitPaidCall(state, 'unknown').allowed).toBe(false);
    expect(admitPaidCall(state, '0').allowed).toBe(false);
  });
});

describePg('paid-test budget (durable)', () => {
  let pool: pg.Pool;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_budget');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_budget'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    await pool.query(
      `UPDATE testing.budget SET cap_minor = '2.00', spent_minor = '0' WHERE id = 'default'`,
    );
  });

  function service(operator = true) {
    return createTestBudgetService({
      store: createTestBudgetStore(pool),
      isOperator: () => operator,
    });
  }

  it('starts at the USD 2 aggregate cap with zero spend', async () => {
    const status = await service().status();
    // Values are normalised to canonical form (2.00 -> 2).
    expect(status.capMinor).toBe('2');
    expect(status.spentMinor).toBe('0');
    expect(status.remainingMinor).toBe('2');
  });

  it('reserves, then confirms spend; remaining shrinks accordingly', async () => {
    const svc = service();
    const reserved = await svc.reserve({ amountMinor: '0.50', category: 'provider', owner: 'op' });
    expect(reserved.ok).toBe(true);
    if (!reserved.ok) return;
    // While reserved, the amount is outstanding, not yet spent.
    let status = await svc.status();
    expect(status.spentMinor).toBe('0');
    expect(status.outstandingMinor).toBe('0.5');
    await svc.settle({
      reservationId: reserved.value.reservationId,
      outcome: 'confirmed',
      actualMinor: '0.40',
    });
    status = await svc.status();
    expect(status.spentMinor).toBe('0.4');
    expect(status.outstandingMinor).toBe('0');
  });

  it('keeps an uncertain reservation outstanding so a crash cannot restore budget', async () => {
    const svc = service();
    const reserved = await svc.reserve({
      amountMinor: '1.00',
      category: 'classifier',
      owner: 'op',
    });
    if (!reserved.ok) throw new Error('reserve failed');
    await svc.settle({ reservationId: reserved.value.reservationId, outcome: 'uncertain' });
    const status = await svc.status();
    expect(status.outstandingMinor).toBe('1');
    // A second identical reservation now sees less remaining budget.
    const second = await svc.reserve({ amountMinor: '1.20', category: 'provider', owner: 'op' });
    expect(second.ok).toBe(false);
  });

  it('counts every retry separately against the aggregate cap', async () => {
    const svc = service();
    for (const attempt of ['0.60', '0.60', '0.60']) {
      const reserved = await svc.reserve({
        amountMinor: attempt,
        category: 'provider',
        owner: 'op',
        detail: 'retry',
      });
      expect(reserved.ok).toBe(true);
      if (reserved.ok) {
        await svc.settle({
          reservationId: reserved.value.reservationId,
          outcome: 'confirmed',
          actualMinor: attempt,
        });
      }
    }
    const status = await svc.status();
    expect(status.spentMinor).toBe('1.8');
    // A fourth retry of the same size would exceed the cap.
    const fourth = await svc.reserve({ amountMinor: '0.60', category: 'provider', owner: 'op' });
    expect(fourth.ok).toBe(false);
  });

  it('holds the cap under concurrent reservations (no overcommit)', async () => {
    const svc = service();
    const attempts = await Promise.all(
      Array.from({ length: 8 }, () =>
        svc.reserve({ amountMinor: '0.50', category: 'provider', owner: 'op' }),
      ),
    );
    const granted = attempts.filter((attempt) => attempt.ok).length;
    // 2.00 / 0.50 = 4 grants exactly; the cap must never be exceeded.
    expect(granted).toBe(4);
    const status = await svc.status();
    expect(status.outstandingMinor).toBe('2');
  });

  it('survives a restart: spend persists in the database, not in memory', async () => {
    const first = service();
    const reserved = await first.reserve({
      amountMinor: '1.50',
      category: 'provider',
      owner: 'op',
    });
    if (!reserved.ok) throw new Error('reserve failed');
    await first.settle({
      reservationId: reserved.value.reservationId,
      outcome: 'confirmed',
      actualMinor: '1.50',
    });

    // A brand-new service over the same pool represents a fresh process.
    const restarted = service();
    const status = await restarted.status();
    expect(status.spentMinor).toBe('1.5');
    const next = await restarted.reserve({
      amountMinor: '1.00',
      category: 'evaluation',
      owner: 'op',
    });
    expect(next.ok).toBe(false);
  });

  it('never resets cumulative spend when the cap changes, and requires operator + reason', async () => {
    const svc = service();
    const reserved = await svc.reserve({ amountMinor: '1.00', category: 'provider', owner: 'op' });
    if (!reserved.ok) throw new Error('reserve failed');
    await svc.settle({
      reservationId: reserved.value.reservationId,
      outcome: 'confirmed',
      actualMinor: '1.00',
    });

    const denied = await service(false).setCap('nobody', '5.00', 'raise it');
    expect(denied.ok).toBe(false);

    const noReason = await svc.setCap('op', '5.00', 'x');
    expect(noReason.ok).toBe(false);

    const raised = await svc.setCap('op', '5.00', 'founder approved a wider test budget');
    expect(raised.ok).toBe(true);
    const status = await svc.status();
    expect(status.capMinor).toBe('5');
    // Cumulative spend is preserved, not silently zeroed.
    expect(status.spentMinor).toBe('1');
  });
});
