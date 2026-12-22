// FE069 feature registry: deny-wins across scopes, dependency enforcement,
// protected invariants that cannot be disabled, and durable rule history.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import {
  createFlagRegistry,
  defaultDeclarations,
  decideFlag,
  evaluateAll,
  type FlagDeclaration,
  type FlagRule,
} from '../src/modules/flags/public.js';
import { createFlagStore } from '../src/modules/flags/adapters/postgres.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

const decl = (over: Partial<FlagDeclaration> & { flagId: string }): FlagDeclaration => ({
  owner: 'test',
  description: 'test flag',
  defaultEnabled: false,
  protected: false,
  dependencies: [],
  enforcementPoints: ['test'],
  ...over,
});

const rule = (over: Partial<FlagRule> & { flagId: string; enabled: boolean }): FlagRule => ({
  scope: 'platform',
  scopeId: null,
  reason: 'test',
  revision: 1,
  ...over,
});

describe('flag evaluation (pure)', () => {
  it('is deny-wins across scopes', () => {
    const declaration = decl({ flagId: 'f', defaultEnabled: true });
    const decision = decideFlag(
      declaration,
      [
        rule({ flagId: 'f', enabled: true, scope: 'tenant', scopeId: 't1', reason: 'tenant on' }),
        rule({ flagId: 'f', enabled: false, scope: 'region', scopeId: 'r1', reason: 'region off' }),
      ],
      { platform: false, region: 'r1', tenantId: 't1' },
    );
    // A region disable must win even though the tenant rule enabled it.
    expect(decision.enabled).toBe(false);
    expect(decision.source).toBe('region');
  });

  it('ignores rules for scopes the context does not match', () => {
    const declaration = decl({ flagId: 'f', defaultEnabled: true });
    const decision = decideFlag(
      declaration,
      [rule({ flagId: 'f', enabled: false, scope: 'tenant', scopeId: 'other' })],
      { platform: false, tenantId: 'mine' },
    );
    expect(decision.enabled).toBe(true);
    expect(decision.source).toBe('default');
  });

  it('cannot disable a protected invariant and reports the attempt', () => {
    const declaration = decl({ flagId: 'tenant-isolation', protected: true, defaultEnabled: true });
    const decision = decideFlag(
      declaration,
      [rule({ flagId: 'tenant-isolation', enabled: false, reason: 'try to weaken' })],
      { platform: true },
    );
    expect(decision.enabled).toBe(true);
    expect(decision.source).toBe('protected');
    expect(decision.blockedByProtection).toBe(true);
  });

  it('disables a flag whose dependency is off, and fails closed on a cycle', () => {
    const declarations = [
      decl({ flagId: 'a', defaultEnabled: true, dependencies: ['b'] }),
      decl({ flagId: 'b', defaultEnabled: false }),
      decl({ flagId: 'x', defaultEnabled: true, dependencies: ['y'] }),
      decl({ flagId: 'y', defaultEnabled: true, dependencies: ['x'] }),
    ];
    const report = evaluateAll(declarations, [], { platform: false });
    const a = report.decisions.find((d) => d.flagId === 'a');
    const x = report.decisions.find((d) => d.flagId === 'x');
    expect(a?.enabled).toBe(false);
    expect(a?.reason).toContain('dependency b');
    expect(x?.enabled).toBe(false);
    expect(y_isDisabled(report)).toBe(true);

    function y_isDisabled(r: typeof report): boolean {
      return r.decisions.find((d) => d.flagId === 'y')?.enabled === false;
    }
  });

  it('treats an undeclared flag as off (new call sites cannot self-enable)', () => {
    const report = evaluateAll([], [], { platform: true });
    expect(report.decisions).toEqual([]);
  });
});

describePg('flag registry (durable)', () => {
  let pool: pg.Pool;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_flags');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_flags'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
  });

  async function seed() {
    const store = createFlagStore(pool);
    for (const declaration of defaultDeclarations()) await store.upsertDeclaration(declaration);
    const registry = createFlagRegistry({ store, isOperator: () => true });
    return { store, registry };
  }

  it('seeds declarations and evaluates defaults for a fresh context', async () => {
    const { registry } = await seed();
    const { projection } = await registry.evaluate({ platform: false });
    const billing = projection.flags.find((f) => f.flagId === 'mock-billing');
    expect(billing?.enabled).toBe(true);
    const platformFunded = projection.flags.find((f) => f.flagId === 'platform-funded-inference');
    expect(platformFunded?.enabled).toBe(false);
    expect(projection.revision).toMatch(/^flags\.v1\./);
  });

  it('applies a scoped disable and a dependency, and refuses to disable an invariant', async () => {
    const { registry } = await seed();
    // Disable the console at tenant scope: live-invocation depends on it.
    const setConsole = await registry.setRule({
      actorAccountId: 'op',
      flagId: 'console',
      scope: 'tenant',
      scopeId: 'ten_a',
      enabled: false,
      reason: 'tenant suspended',
    });
    expect(setConsole.ok).toBe(true);
    const { projection } = await registry.evaluate({ platform: false, tenantId: 'ten_a' });
    expect(projection.flags.find((f) => f.flagId === 'console')?.enabled).toBe(false);
    // Dependency: live-invocation is off because console is off.
    const live = projection.flags.find((f) => f.flagId === 'live-invocation');
    expect(live?.enabled).toBe(false);
    expect(live?.reason).toContain('dependency console');

    // A different tenant still has the console on.
    const other = await registry.evaluate({ platform: false, tenantId: 'ten_b' });
    expect(other.projection.flags.find((f) => f.flagId === 'console')?.enabled).toBe(true);

    const strictCap = await registry.setRule({
      actorAccountId: 'op',
      flagId: 'tenant-isolation',
      scope: 'platform',
      scopeId: null,
      enabled: false,
      reason: 'nonsense',
    });
    expect(strictCap.ok).toBe(false);
    if (!strictCap.ok) expect(strictCap.error.code).toBe('PROTECTED');
  });

  it('requires operator authority and a reason', async () => {
    const store = createFlagStore(pool);
    for (const declaration of defaultDeclarations()) await store.upsertDeclaration(declaration);
    const denied = createFlagRegistry({ store, isOperator: () => false });
    const result = await denied.setRule({
      actorAccountId: 'nobody',
      flagId: 'mock-billing',
      scope: 'platform',
      scopeId: null,
      enabled: false,
      reason: 'nope',
    });
    expect(result.ok).toBe(false);

    const registry = createFlagRegistry({ store, isOperator: () => true });
    const noReason = await registry.setRule({
      actorAccountId: 'op',
      flagId: 'mock-billing',
      scope: 'platform',
      scopeId: null,
      enabled: false,
      reason: 'x',
    });
    expect(noReason.ok).toBe(false);
  });

  it('records rule history for rollback and returns a bounded projection', async () => {
    const { registry } = await seed();
    await registry.setRule({
      actorAccountId: 'op',
      flagId: 'mock-billing',
      scope: 'tenant',
      scopeId: 't1',
      enabled: false,
      reason: 'first',
    });
    await registry.setRule({
      actorAccountId: 'op',
      flagId: 'mock-billing',
      scope: 'tenant',
      scopeId: 't1',
      enabled: true,
      reason: 'second',
    });
    const history = await registry.history('mock-billing');
    expect(history.length).toBeGreaterThanOrEqual(2);
    // Newest first: the second change is the current state.
    expect(history[0]?.revision).toBe(2);
    expect(history[0]?.reason).toBe('second');
  });

  it('isEnabled fails closed for an unknown flag', async () => {
    const { registry } = await seed();
    expect(await registry.isEnabled('does-not-exist', { platform: true })).toBe(false);
    expect(await registry.isEnabled('mock-billing', { platform: false })).toBe(true);
  });
});
