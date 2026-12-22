// FE059: privacy-conscious analytics. The critical assertions are the negative
// ones: a disabled or denied workspace records nothing, an off-allowlist event is
// refused, prompt/output/secret content cannot be stored even if a caller passes
// it, and a demonstration payment is never counted as revenue.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createAnalyticsStore, createAnalyticsService } from '../src/modules/analytics/public.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';
import type { AnalyticsConfig } from '../src/modules/analytics/public.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

describePg('analytics service (FE059)', () => {
  let pool: pg.Pool;

  function build(config: AnalyticsConfig) {
    return createAnalyticsService({ store: createAnalyticsStore(pool), config });
  }

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_analytics');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_analytics'), 4);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    // Use the shared truncate so the advisory lock serializes against other
    // files rather than racing a raw DELETE.
    await truncateAll(pool);
  });

  it('records an allowlisted event with sanitized properties', async () => {
    const service = build({ enabled: true, destination: 'first-party', consented: true });
    const result = await service.record({
      name: 'key.issued',
      workspaceId: 'ws_1',
      actorAccountId: 'acc_1',
      properties: { applicationId: 'app_1', profile: 'coding-agent' },
    });
    expect(result.recorded).toBe(true);
    const rows = await pool.query(`SELECT name, properties FROM analytics.events`);
    expect(rows.rowCount).toBe(1);
    const row = rows.rows[0] as { name: string; properties: Record<string, unknown> };
    expect(row.name).toBe('key.issued');
    expect(row.properties['profile']).toBe('coding-agent');
  });

  it('records nothing when disabled or when consent is denied', async () => {
    const disabled = build({ enabled: false, destination: 'first-party', consented: true });
    const denied = build({ enabled: true, destination: 'first-party', consented: false });
    expect((await disabled.record({ name: 'request.observed' })).recorded).toBe(false);
    expect((await denied.record({ name: 'request.observed' })).recorded).toBe(false);
    const rows = await pool.query(`SELECT count(*)::int AS n FROM analytics.events`);
    expect((rows.rows[0] as { n: number }).n).toBe(0);
  });

  it('refuses an event name outside the allowlist', async () => {
    const service = build({ enabled: true, destination: 'first-party', consented: true });
    const result = await service.record({ name: 'user.browsed.secretly' });
    expect(result.recorded).toBe(false);
    expect(result.reason).toContain('allowlist');
  });

  it('cannot store prompt, output or secret content even when a caller passes it', async () => {
    const service = build({ enabled: true, destination: 'first-party', consented: true });
    await service.record({
      name: 'request.completed',
      properties: {
        candidateId: 'cand_ok',
        prompt: 'my private prompt',
        completion: 'the model answer',
        apiKey: 'hmk_should_not_persist',
        body: 'full ticket body',
      },
    });
    const rows = await pool.query(`SELECT properties FROM analytics.events`);
    const serialized = JSON.stringify(rows.rows[0]);
    expect(serialized).not.toContain('private prompt');
    expect(serialized).not.toContain('model answer');
    expect(serialized).not.toContain('hmk_should_not_persist');
    expect(serialized).not.toContain('full ticket body');
    expect(serialized).toContain('cand_ok');
  });

  it('never counts a demonstration payment as revenue', async () => {
    const service = build({ enabled: true, destination: 'first-party', consented: true });
    await service.record({
      name: 'billing.demo_checkout_completed',
      properties: { planId: 'demo' },
    });
    const summary = await service.summary(30);
    expect(summary.revenueEvents).toBe(0);
    // The event is a funnel observation, not a revenue line.
    expect(summary.lines.some((line) => line.name === 'billing.demo_checkout_completed')).toBe(
      true,
    );
  });

  it('reports a first-party funnel without a third-party destination', async () => {
    const service = build({ enabled: true, destination: 'operator', consented: true });
    await service.record({ name: 'signup.started' });
    await service.record({ name: 'signup.completed' });
    await service.record({ name: 'request.observed' });
    const summary = await service.summary(30);
    expect(summary.lines.reduce((sum, line) => sum + line.count, 0)).toBe(3);
  });
});
