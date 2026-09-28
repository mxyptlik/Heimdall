// FE021 readiness truthfulness + FE022 tool-library validation.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { buildReadiness } from '../src/modules/readiness/public.js';
import {
  MAX_SCHEMA_DEPTH,
  createToolLibraryService,
  createToolLibraryStore,
  schemaDepth,
} from '../src/modules/tools/public.js';
import { createIdentityStore } from '../src/modules/identity/adapters/postgres.js';
import { createWorkspaceStore } from '../src/modules/identity/adapters/workspaces-postgres.js';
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

describe('readiness truthfulness (FE021)', () => {
  const base = {
    catalogActive: true,
    servableCandidates: 3,
    providersConfigured: ['openrouter'],
    classifierConfigured: true,
    workspaceConnectionsReady: true,
  };

  it('is ready only when every inference input is present', () => {
    const { private: report, publicView } = buildReadiness(base);
    expect(report.status).toBe('ready');
    expect(report.inferenceReady).toBe(true);
    expect(publicView.inferenceReady).toBe(true);
  });

  it('reports not_ready when no provider is configured instead of guessing', () => {
    const { private: report } = buildReadiness({ ...base, providersConfigured: [] });
    expect(report.status).toBe('not_ready');
    expect(report.inferenceReady).toBe(false);
    const component = report.components.find((c) => c.id === 'completion_provider');
    expect(component?.state).toBe('not_ready');
    expect(component?.requiresOperatorAction).toBe(true);
  });

  it('reports not_ready when measured evidence is absent even with a catalog', () => {
    const { private: report } = buildReadiness({ ...base, servableCandidates: 0 });
    expect(report.inferenceReady).toBe(false);
    expect(report.components.find((c) => c.id === 'model_evidence')?.state).toBe('not_ready');
  });

  it('never places a credential or an internal host in the report', () => {
    const { private: report } = buildReadiness(base);
    const serialized = JSON.stringify(report);
    for (const forbidden of ['sk-', 'Bearer', 'http://', 'postgres', 'localhost', '127.0.0.1']) {
      expect(serialized).not.toContain(forbidden);
    }
  });

  it('keeps account readiness separate from inference readiness', () => {
    const { private: report } = buildReadiness({ ...base, catalogActive: false });
    expect(report.accountReady).toBe(true);
    expect(report.inferenceReady).toBe(false);
  });
});

describePg('tool library (FE022)', () => {
  let pool: pg.Pool;
  let aliceId: string;
  let workspaceId: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_tools');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_tools'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    const accounts = createIdentityStore(pool);
    aliceId = (await accounts.upsertAccountFromIdentity(ALICE, Date.now())).accountId;
    await pool.query(`INSERT INTO access.tenants (id) VALUES ($1) ON CONFLICT DO NOTHING`, [
      'ws_tools000000001',
    ]);
    await pool.query(
      `INSERT INTO identity.workspaces (id, name, status, created_by_account_id) VALUES ($1, 'Tools WS', 'active', $2) ON CONFLICT DO NOTHING`,
      ['ws_tools000000001', aliceId],
    );
    await pool.query(
      `INSERT INTO identity.memberships (id, workspace_id, account_id, role, status, joined_at)
       VALUES ('mem_tools000001', $1, $2, 'developer', 'active', now()) ON CONFLICT DO NOTHING`,
      ['ws_tools000000001', aliceId],
    );
    workspaceId = 'ws_tools000000001';
  });

  function service() {
    const workspaceStore = createWorkspaceStore(pool);
    return createToolLibraryService({
      store: createToolLibraryStore(pool),
      getMembership: (ws, account) => workspaceStore.getMembership(ws, account),
    });
  }

  it('stores a validated definition and lists it', async () => {
    const svc = service();
    const created = await svc.create(aliceId, workspaceId, {
      toolId: 'read_file',
      version: 'v1',
      description: 'Read a file from the workspace.',
      inputSchema: { type: 'object', properties: { path: { type: 'string' } } },
      sideEffect: 'read',
      essential: true,
    });
    expect(created.ok).toBe(true);
    const list = await svc.list(aliceId, workspaceId);
    expect(list.ok && list.value).toHaveLength(1);
    if (list.ok) expect(list.value[0]?.essential).toBe(true);
  });

  it('rejects a duplicate id+version as a conflict', async () => {
    const svc = service();
    const write = {
      toolId: 'dup',
      version: 'v1',
      description: 'x',
      inputSchema: { type: 'object' },
      sideEffect: 'read' as const,
    };
    expect((await svc.create(aliceId, workspaceId, write)).ok).toBe(true);
    const second = await svc.create(aliceId, workspaceId, write);
    expect(second.ok).toBe(false);
    if (!second.ok) expect(second.error.code).toBe('CONFLICT');
  });

  it('rejects an oversized and a too-deep schema explicitly', async () => {
    const svc = service();
    const tooBig = {
      toolId: 'big',
      version: 'v1',
      description: 'x',
      inputSchema: { blob: 'x'.repeat(70 * 1024) },
      sideEffect: 'read' as const,
    };
    const bigResult = await svc.create(aliceId, workspaceId, tooBig);
    expect(bigResult.ok).toBe(false);

    let deep: Record<string, unknown> = { type: 'object' };
    for (let i = 0; i < MAX_SCHEMA_DEPTH + 3; i += 1)
      deep = { type: 'object', properties: { child: deep } };
    const deepResult = await svc.create(aliceId, workspaceId, {
      toolId: 'deep',
      version: 'v1',
      description: 'x',
      inputSchema: deep,
      sideEffect: 'read',
    });
    expect(deepResult.ok).toBe(false);
    expect(schemaDepth(deep)).toBeGreaterThan(MAX_SCHEMA_DEPTH);
  });

  it('rejects an invalid side effect and a blank description', async () => {
    const svc = service();
    const badSide = await svc.create(aliceId, workspaceId, {
      toolId: 't',
      version: 'v1',
      description: 'x',
      inputSchema: {},
      sideEffect: 'execute' as never,
    });
    expect(badSide.ok).toBe(false);
    const blank = await svc.create(aliceId, workspaceId, {
      toolId: 't',
      version: 'v1',
      description: '',
      inputSchema: {},
      sideEffect: 'read',
    });
    expect(blank.ok).toBe(false);
  });
});
