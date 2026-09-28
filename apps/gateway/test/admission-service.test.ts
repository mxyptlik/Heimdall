// FE071 admission: invite-only default, open mode, allowlist, verified-only,
// conservative email matching, audit, and enforcement at the verified bootstrap.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import {
  createAdmissionService,
  createAdmissionStore,
  decideAdmission,
  normalizeEmailForComparison,
} from '../src/modules/admission/public.js';
import { createIdentityStore } from '../src/modules/identity/adapters/postgres.js';
import { createIdentityService } from '../src/modules/identity/application/service.js';
import { createLocalTestIssuer } from '../src/modules/identity/adapters/oidc.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

describe('admission decision (pure)', () => {
  const base = { mode: 'invite-only' as const, allowlist: ['Dev@Example.test'], verified: true };

  it('defaults to invite-only and admits only allowlisted verified addresses', () => {
    expect(decideAdmission({ ...base, email: 'dev@example.test' }).admitted).toBe(true);
    expect(decideAdmission({ ...base, email: 'stranger@example.test' }).admitted).toBe(false);
  });

  it('never admits an unverified address, even in open mode', () => {
    const open = { mode: 'open' as const, allowlist: [], verified: false };
    const decision = decideAdmission({ ...open, email: 'anyone@example.test' });
    expect(decision.admitted).toBe(false);
    expect(decision.reason).toContain('not verified');
  });

  it('admits any verified address in open mode', () => {
    const decision = decideAdmission({
      email: 'anyone@example.test',
      verified: true,
      mode: 'open',
      allowlist: [],
    });
    expect(decision.admitted).toBe(true);
  });

  it('does not strip dots or plus suffixes from an address', () => {
    // A plus-tagged address is a different mailbox at most providers.
    const decision = decideAdmission({
      email: 'dev+tag@example.test',
      verified: true,
      mode: 'invite-only',
      allowlist: ['dev@example.test'],
    });
    expect(decision.admitted).toBe(false);
    expect(normalizeEmailForComparison('  Dev+Tag@Example.test ')).toBe('dev+tag@example.test');
  });

  it('admits only a verified configured bootstrap email and audits the decision', async () => {
    const audit: {
      email: string;
      decision: { admitted: boolean; reason: string; mode: 'invite-only' };
    }[] = [];
    const service = createAdmissionService({
      store: {
        getMode: async () => 'invite-only',
        listAllowlist: async () => [],
        recordDecision: async (entry: {
          email: string;
          decision: { admitted: boolean; reason: string; mode: 'invite-only' };
        }) => {
          audit.push(entry);
        },
      } as never,
      isOperator: () => false,
      bootstrapEmails: ['Founder@Example.test'],
    });
    const allowed = await service.decide('founder@example.test', true);
    const unverified = await service.decide('founder@example.test', false);
    expect(allowed.admitted).toBe(true);
    expect(allowed.reason).toBe('verified platform bootstrap email');
    expect(unverified.admitted).toBe(false);
    expect(audit).toHaveLength(2);
  });
});

describePg('admission service (durable)', () => {
  let pool: pg.Pool;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_admission');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_admission'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    // `admission.config` is deliberately not truncated (it is migration-seeded
    // configuration), so reset the mode per test: a leaked `open` from another
    // test would otherwise mask an invite-only denial.
    await pool.query(`UPDATE admission.config SET mode = 'invite-only' WHERE id = 'default'`);
  });

  function service(operator = true, bootstrapEmails: string[] = []) {
    return createAdmissionService({
      store: createAdmissionStore(pool),
      isOperator: () => operator,
      bootstrapEmails,
    });
  }

  it('starts invite-only and refuses a non-operator', async () => {
    const svc = service(false);
    const denied = await svc.getConfig('nobody');
    expect(denied.ok).toBe(false);
    if (!denied.ok) expect(denied.error.code).toBe('FORBIDDEN');

    const op = service();
    const config = await op.getConfig('op');
    expect(config.ok).toBe(true);
    if (config.ok) expect(config.value.mode).toBe('invite-only');
  });

  it('adds and removes allowlist entries durably, and admits the listed address', async () => {
    const svc = service();
    await svc.addEmail('op', 'founder@example.test', 'founder');
    const admitted = await svc.decide('founder@example.test', true);
    expect(admitted.admitted).toBe(true);
    const stranger = await svc.decide('stranger@example.test', true);
    expect(stranger.admitted).toBe(false);

    const removed = await svc.removeEmail('op', 'founder@example.test');
    expect(removed.ok && removed.value.removed).toBe(true);
    const afterRemoval = await svc.decide('founder@example.test', true);
    expect(afterRemoval.admitted).toBe(false);
  });

  it('switches to open mode and admits new verified addresses', async () => {
    const svc = service();
    const switched = await svc.setMode('op', 'open');
    expect(switched.ok).toBe(true);
    const decision = await svc.decide('anyone@example.test', true);
    expect(decision.admitted).toBe(true);
    expect(decision.mode).toBe('open');
  });

  it('admits only a verified configured founder through invite-only mode and audits it', async () => {
    const svc = service(true, ['Founder@Example.test']);
    const admitted = await svc.decide('founder@example.test', true);
    expect(admitted.admitted).toBe(true);
    expect(admitted.reason).toBe('verified platform bootstrap email');
    const unverified = await svc.decide('founder@example.test', false);
    expect(unverified.admitted).toBe(false);
    const audit = await svc.audit('op');
    expect(audit.ok).toBe(true);
    if (audit.ok)
      expect(
        audit.value.filter((row) => row.email.toLowerCase() === 'founder@example.test'),
      ).toHaveLength(2);
  });

  it('rejects an invalid mode and an invalid email', async () => {
    const svc = service();
    const badMode = await svc.setMode('op', 'everything' as never);
    expect(badMode.ok).toBe(false);
    const badEmail = await svc.addEmail('op', 'not-an-address');
    expect(badEmail.ok).toBe(false);
  });

  it('audits every decision and keeps the audit immutable-readable', async () => {
    const svc = service();
    await svc.addEmail('op', 'listed@example.test', null);
    await svc.decide('listed@example.test', true);
    await svc.decide('unlisted@example.test', true);
    const audit = await svc.audit('op');
    expect(audit.ok).toBe(true);
    if (!audit.ok) return;
    expect(audit.value.some((a) => a.decision === 'admitted')).toBe(true);
    expect(audit.value.some((a) => a.decision === 'denied')).toBe(true);
  });

  it('enforces admission at the verified bootstrap, so an IdP-created user cannot bypass it', async () => {
    const svc = service();
    const accounts = createIdentityStore(pool);
    const issuer = createLocalTestIssuer([
      {
        provider: 'local-test',
        subject: 'local|outsider',
        email: 'outsider@example.test',
        emailVerified: true,
        fullName: 'Outsider',
      },
    ]);
    const identityService = createIdentityService({
      store: accounts,
      oidc: issuer,
      redirectUri: 'https://console.test/cb',
      cookieSecure: false,
      decideAdmission: (email, verified) => svc.decide(email, verified),
    });
    const started = await identityService.startLogin({ returnTo: '/console' });
    if (!started.ok) throw new Error('startLogin failed');
    const url = new URL(started.value.authorizeUrl);
    const code = issuer.grantCode({
      subject: 'local|outsider',
      nonce: url.searchParams.get('nonce') as string,
      codeChallenge: url.searchParams.get('code_challenge') as string,
      redirectUri: url.searchParams.get('redirect_uri') as string,
    });
    const completed = await identityService.completeLogin({ state: started.value.state, code });
    expect(completed.ok).toBe(false);
    if (completed.ok) return;
    expect(completed.error.code).toBe('FORBIDDEN');
    expect(completed.error.message).toContain('invite-only');

    // Allowlisting the address lets the same flow succeed.
    await svc.addEmail('op', 'outsider@example.test', null);
    const started2 = await identityService.startLogin({ returnTo: '/console' });
    if (!started2.ok) throw new Error('second startLogin failed');
    const url2 = new URL(started2.value.authorizeUrl);
    const code2 = issuer.grantCode({
      subject: 'local|outsider',
      nonce: url2.searchParams.get('nonce') as string,
      codeChallenge: url2.searchParams.get('code_challenge') as string,
      redirectUri: url2.searchParams.get('redirect_uri') as string,
    });
    const completed2 = await identityService.completeLogin({
      state: started2.value.state,
      code: code2,
    });
    expect(completed2.ok).toBe(true);
  });
});
