// FE070 connections: authenticated encryption, write-only secrets, SSRF
// validation, funding separation and cross-tenant isolation.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import {
  createConnectionService,
  createConnectionStore,
  createSecretStore,
  redactSecret,
  validateEndpoint,
} from '../src/modules/connections/public.js';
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
const SECRET = 'sk-live-SUPERSECRET-value-1234567890';

describe('secret store', () => {
  it('round-trips through authenticated encryption and never stores plaintext', () => {
    const store = createSecretStore({ keyId: 'k1', material: 'wrapping-material-abc-0123456789' });
    const wrapped = store.wrap(SECRET);
    expect(wrapped.ciphertext).not.toContain(SECRET);
    expect(wrapped.ciphertext.length).toBeGreaterThan(0);
    expect(store.unwrap(wrapped)).toBe(SECRET);
  });

  it('refuses to unwrap with a mismatched key id instead of misreading', () => {
    const a = createSecretStore({ keyId: 'k1', material: 'material-a-0123456789abcdef' });
    const b = createSecretStore({ keyId: 'k2', material: 'material-b-0123456789abcdef' });
    const wrapped = a.wrap(SECRET);
    expect(() => b.unwrap(wrapped)).toThrow(/uses key k1/);
  });

  it('redacts secret material from arbitrary text', () => {
    expect(redactSecret(`error with ${SECRET} inside`, SECRET)).not.toContain(SECRET);
  });
});

describe('endpoint validation (SSRF)', () => {
  it('blocks loopback, private, link-local and metadata targets', () => {
    for (const host of [
      'https://127.0.0.1/x',
      'https://10.0.0.5/x',
      'https://192.168.1.1/x',
      'https://169.254.169.254/latest',
      'https://localhost/x',
      'https://metadata.google.internal/x',
    ]) {
      expect(validateEndpoint(host, { allowPrivateNetwork: false }).allowed, host).toBe(false);
    }
  });

  it('blocks IPv6 loopback, private, link-local and IPv4-mapped targets', () => {
    // The WHATWG URL parser returns an IPv6 host WITH brackets, so a bare
    // `host === '::1'` comparison never matched and every IPv6 private target was
    // allowed. These are the forms that slipped through.
    for (const host of [
      'https://[::1]/v1',
      'https://[::]/v1',
      'https://[fc00::1]/v1',
      'https://[fd12:3456::1]/v1',
      'https://[fe80::1]/v1',
      'https://[fe8f::1]/v1',
      'https://[::ffff:127.0.0.1]/v1',
      'https://[::ffff:169.254.169.254]/latest',
      // IPv4-mapped written with hexadecimal pairs rather than a dotted quad.
      'https://[::ffff:7f00:1]/v1',
      'https://[::ffff:a9fe:a9fe]/latest',
    ]) {
      expect(validateEndpoint(host, { allowPrivateNetwork: false }).allowed, host).toBe(false);
    }
    // A public IPv6 literal is still permitted.
    expect(
      validateEndpoint('https://[2606:4700:4700::1111]/v1', { allowPrivateNetwork: false }).allowed,
      'public IPv6',
    ).toBe(true);
  });

  it('blocks the unspecified IPv4 range, which resolves to the local host', () => {
    for (const host of ['https://0.0.0.0/v1', 'https://0.1.2.3/v1']) {
      expect(validateEndpoint(host, { allowPrivateNetwork: false }).allowed, host).toBe(false);
    }
  });

  it('blocks http unless a private-network self-host connection allows it', () => {
    expect(
      validateEndpoint('http://api.example.com/v1', { allowPrivateNetwork: false }).allowed,
    ).toBe(false);
    expect(
      validateEndpoint('http://127.0.0.1:11434/v1', { allowPrivateNetwork: false }).allowed,
    ).toBe(false);
    expect(
      validateEndpoint('http://127.0.0.1:11434/v1', { allowPrivateNetwork: true }).allowed,
    ).toBe(true);
  });

  it('allows a public https endpoint', () => {
    expect(
      validateEndpoint('https://api.openai.com/v1', { allowPrivateNetwork: false }).allowed,
    ).toBe(true);
  });
});

describePg('connection service', () => {
  let pool: pg.Pool;
  let aliceId: string;
  let workspaceId: string;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_connections');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_connections'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    const accounts = createIdentityStore(pool);
    aliceId = (await accounts.upsertAccountFromIdentity(ALICE, Date.now())).accountId;
    await pool.query(`INSERT INTO access.tenants (id) VALUES ($1) ON CONFLICT DO NOTHING`, [
      'ws_conn0000000001',
    ]);
    await pool.query(
      `INSERT INTO identity.workspaces (id, name, status, created_by_account_id) VALUES ($1, 'Conn WS', 'active', $2) ON CONFLICT DO NOTHING`,
      ['ws_conn0000000001', aliceId],
    );
    await pool.query(
      `INSERT INTO identity.memberships (id, workspace_id, account_id, role, status, joined_at)
       VALUES ('mem_conn00000001', $1, $2, 'owner', 'active', now()) ON CONFLICT DO NOTHING`,
      ['ws_conn0000000001', aliceId],
    );
    workspaceId = 'ws_conn0000000001';
  });

  function service(platformFunded = false) {
    const workspaceStore = createWorkspaceStore(pool);
    return createConnectionService({
      store: createConnectionStore(pool),
      secrets: createSecretStore({ keyId: 'k1', material: 'test-wrapping-material-0123456789' }),
      getMembership: (ws, account) => workspaceStore.getMembership(ws, account),
      platformFundedEnabled: () => platformFunded,
    });
  }

  it('creates a connection and never returns the secret', async () => {
    const svc = service();
    const created = await svc.create({
      actorAccountId: aliceId,
      workspaceId,
      provider: 'openrouter',
      label: 'My OpenRouter',
      models: ['openai/gpt-x'],
      secret: SECRET,
      fundingMode: 'byok',
    });
    expect(created.ok).toBe(true);
    if (!created.ok) return;
    const record = created.value as unknown as Record<string, unknown>;
    expect(record['secret']).toBeUndefined();
    expect(JSON.stringify(created.value)).not.toContain(SECRET);

    const list = await svc.list(aliceId, workspaceId);
    expect(list.ok).toBe(true);
    if (!list.ok) return;
    expect(JSON.stringify(list.value)).not.toContain(SECRET);
    // The ciphertext in the database does not contain the plaintext either.
    const rows = await pool.query(`SELECT ciphertext FROM connections.secrets`);
    expect((rows.rows[0] as { ciphertext: string }).ciphertext).not.toContain(SECRET);
  });

  it('rejects an SSRF target and a private target without explicit consent', async () => {
    const svc = service();
    const loopback = await svc.create({
      actorAccountId: aliceId,
      workspaceId,
      provider: 'openai-compatible',
      label: 'Local',
      baseUrl: 'http://127.0.0.1:11434/v1',
      models: ['local'],
      secret: SECRET,
      fundingMode: 'byok',
    });
    expect(loopback.ok).toBe(false);
    if (!loopback.ok) expect(loopback.error.code).toBe('ENDPOINT_REJECTED');

    const metadata = await svc.create({
      actorAccountId: aliceId,
      workspaceId,
      provider: 'openai-compatible',
      label: 'Metadata',
      baseUrl: 'https://169.254.169.254/latest',
      models: ['x'],
      secret: SECRET,
      fundingMode: 'byok',
    });
    expect(metadata.ok).toBe(false);
  });

  it('allows an explicitly-approved private self-host endpoint', async () => {
    const svc = service();
    const local = await svc.create({
      actorAccountId: aliceId,
      workspaceId,
      provider: 'openai-compatible',
      label: 'Local',
      baseUrl: 'http://127.0.0.1:11434/v1',
      models: ['local'],
      secret: SECRET,
      fundingMode: 'byok',
      allowPrivateNetwork: true,
    });
    expect(local.ok).toBe(true);
  });

  it('refuses platform funding unless the separate entitlement is on', async () => {
    const off = service(false);
    const denied = await off.create({
      actorAccountId: aliceId,
      workspaceId,
      provider: 'openrouter',
      label: 'Platform',
      models: ['x'],
      secret: SECRET,
      fundingMode: 'platform',
    });
    expect(denied.ok).toBe(false);
    if (!denied.ok) expect(denied.error.code).toBe('FORBIDDEN');

    const on = service(true);
    const allowed = await on.create({
      actorAccountId: aliceId,
      workspaceId,
      provider: 'openrouter',
      label: 'Platform',
      models: ['x'],
      secret: SECRET,
      fundingMode: 'platform',
    });
    expect(allowed.ok).toBe(true);
  });

  it('rotates with a version bump and revokes without deleting history', async () => {
    const svc = service();
    const created = await svc.create({
      actorAccountId: aliceId,
      workspaceId,
      provider: 'openrouter',
      label: 'Rot',
      models: ['x'],
      secret: 'first-secret-value',
      fundingMode: 'byok',
    });
    if (!created.ok) throw new Error('create failed');
    const rotated = await svc.rotate({
      actorAccountId: aliceId,
      workspaceId,
      connectionId: created.value.connectionId,
      secret: 'second-secret-value',
    });
    expect(rotated.ok && rotated.value.secretVersion === 2).toBe(true);

    const revoked = await svc.revoke({
      actorAccountId: aliceId,
      workspaceId,
      connectionId: created.value.connectionId,
    });
    expect(revoked.ok && revoked.value.status === 'revoked').toBe(true);
    // The secret row still exists (audit), but the connection is unusable.
    const wrapped = await createConnectionStore(pool).getWrapped(
      workspaceId,
      created.value.connectionId,
    );
    expect(wrapped).toBeNull();
    const audit = await createConnectionStore(pool).audit(created.value.connectionId);
    expect(audit.some((a) => a.action === 'rotate')).toBe(true);
    expect(audit.some((a) => a.action === 'revoke')).toBe(true);
  });

  it('denies cross-workspace access', async () => {
    const svc = service();
    const created = await svc.create({
      actorAccountId: aliceId,
      workspaceId,
      provider: 'openrouter',
      label: 'Mine',
      models: ['x'],
      secret: SECRET,
      fundingMode: 'byok',
    });
    if (!created.ok) throw new Error('create failed');
    const foreign = await svc.get(aliceId, 'ws_other00000001', created.value.connectionId);
    expect(foreign.ok).toBe(false);
  });
});
