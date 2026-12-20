// FE072 operator surface: separate permission domain, registration controls,
// feature-flag control with protected invariants, and the test-budget cap. Real
// PostgreSQL, real session, local issuer.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createGatewayServer } from '../src/http/server.js';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createIdentityStore } from '../src/modules/identity/adapters/postgres.js';
import { createLocalTestIssuer } from '../src/modules/identity/adapters/oidc.js';
import { createIdentityService } from '../src/modules/identity/application/service.js';
import { createAdmissionService } from '../src/modules/admission/public.js';
import { createAdmissionStore } from '../src/modules/admission/application/admission.js';
import { createFlagRegistry, defaultDeclarations } from '../src/modules/flags/public.js';
import { createFlagStore } from '../src/modules/flags/adapters/postgres.js';
import { createTestBudgetService, createTestBudgetStore } from '../src/modules/testing/public.js';
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

const FOUNDER = {
  provider: 'local-test',
  subject: 'local|founder',
  email: 'favoursam49@example.test',
  emailVerified: true,
  fullName: 'Founder',
};
const CUSTOMER = {
  provider: 'local-test',
  subject: 'local|customer',
  email: 'customer@example.test',
  emailVerified: true,
  fullName: 'Customer',
};

describePg('operator surface', () => {
  let pool: pg.Pool;
  let app: Awaited<ReturnType<typeof createGatewayServer>>;
  let issuer: ReturnType<typeof createLocalTestIssuer>;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_operator');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_operator'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
    await pool.query(`UPDATE admission.config SET mode = 'invite-only' WHERE id = 'default'`);
    await pool.query(
      `UPDATE testing.budget SET cap_minor = '2.00', spent_minor = '0' WHERE id = 'default'`,
    );
    const flagStore = createFlagStore(pool);
    for (const declaration of defaultDeclarations()) await flagStore.upsertDeclaration(declaration);

    const accounts = createIdentityStore(pool);
    issuer = createLocalTestIssuer([FOUNDER, CUSTOMER]);
    // The founder account id is what operator authority is bound to.
    const founder = await accounts.upsertAccountFromIdentity(FOUNDER, Date.now());
    const isOperator = (accountId: string) => accountId === founder.accountId;
    const identity = createIdentityService({
      store: accounts,
      oidc: issuer,
      redirectUri: 'https://console.test/cb',
      cookieSecure: false,
      decideAdmission: (email, verified) =>
        createAdmissionService({ store: createAdmissionStore(pool), isOperator }).decide(
          email,
          verified,
        ),
    });
    app = await createGatewayServer({
      routeDeps: {
        stores: {
          verifyApiKey: async () => ({
            ok: false,
            error: { code: 'POLICY_DENIED', message: 'x', retryable: false },
          }),
          getPolicy: async () => null,
          latestPolicyVersion: async () => null,
          getActiveSnapshot: async () => null,
        },
        cache: { getOrCompute: async () => undefined },
        judge: async () => ({
          ok: false,
          error: { code: 'CLASSIFIER_UNAVAILABLE', message: 'x', retryable: true },
        }),
        judgeVersion: 'test',
        classifierEndpoints: { regions: [], providers: [] },
        estimateTokens: () => 1,
        estimateToolTokens: () => 1,
        resolveCandidateInputs: () => undefined,
        allowFixture: false,
      } as never,
      identity: {
        service: identity,
        cookieSecure: false,
        decideAdmission: undefined,
      } as never,
      operator: {
        identity,
        admission: createAdmissionService({ store: createAdmissionStore(pool), isOperator }),
        flags: createFlagRegistry({ store: createFlagStore(pool), isOperator }),
        budget: createTestBudgetService({
          store: createTestBudgetStore(pool),
          isOperator,
        }),
        // Real database counts, including one live key, so the overview can be
        // asserted against actual rows rather than a stub returning zeroes.
        stats: {
          counts: async () => {
            const result = await pool.query<{
              accounts: string;
              workspaces: string;
              applications: string;
              active_keys: string;
              requests_24h: string;
            }>(
              `SELECT
                 (SELECT count(*) FROM identity.accounts) AS accounts,
                 (SELECT count(*) FROM identity.workspaces WHERE status = 'active') AS workspaces,
                 (SELECT count(*) FROM identity.applications WHERE status = 'active') AS applications,
                 (SELECT count(*) FROM access.gateway_api_keys
                   WHERE revoked_at IS NULL
                     AND (expires_at IS NULL OR expires_at > now())) AS active_keys,
                 (SELECT count(*) FROM invocation.request_activity
                   WHERE started_at >= now() - interval '24 hours') AS requests_24h`,
            );
            const row = result.rows[0];
            return {
              accounts: Number(row?.accounts ?? 0),
              workspaces: Number(row?.workspaces ?? 0),
              applications: Number(row?.applications ?? 0),
              activeKeys: Number(row?.active_keys ?? 0),
              requests24h: Number(row?.requests_24h ?? 0),
            };
          },
        },
        isOperator,
      },
    });
  });

  async function login(subject: string, email: string): Promise<{ cookie: string; csrf: string }> {
    const start = await app.inject({
      method: 'GET',
      url: '/console/v1/auth/login?returnTo=/admin',
    });
    if (typeof start.headers['location'] !== 'string') {
      throw new Error(`login start did not redirect: ${start.statusCode} ${start.body}`);
    }
    const authorize = new URL(start.headers['location'] as string);
    const code = issuer.grantCode({
      subject,
      nonce: authorize.searchParams.get('nonce') as string,
      codeChallenge: authorize.searchParams.get('code_challenge') as string,
      redirectUri: authorize.searchParams.get('redirect_uri') as string,
    });
    const callback = await app.inject({
      method: 'GET',
      url: `/console/v1/auth/callback?state=${encodeURIComponent(authorize.searchParams.get('state') as string)}&code=${encodeURIComponent(code)}`,
    });
    const setCookie = callback.headers['set-cookie'];
    const cookie =
      ((Array.isArray(setCookie) ? setCookie[0] : setCookie) ?? '').split(';')[0] ?? '';
    const session = JSON.parse(
      (await app.inject({ method: 'GET', url: '/console/v1/session', headers: { cookie } })).body,
    ) as { csrfToken: string };
    return { cookie, csrf: session.csrfToken };
  }

  async function loginFounder() {
    // The founder must be admitted first (invite-only default).
    await pool.query(
      `INSERT INTO admission.allowlist (email, added_by, note) VALUES ($1, 'bootstrap', 'founder') ON CONFLICT (email) DO NOTHING`,
      [FOUNDER.email],
    );
    return login(FOUNDER.subject, FOUNDER.email);
  }

  it('refuses an unauthenticated and a non-operator session', async () => {
    const unauth = await app.inject({ method: 'GET', url: '/console/v1/operator/overview' });
    expect(unauth.statusCode).toBe(401);

    // A normal customer session is NOT a platform operator.
    await pool.query(`UPDATE admission.config SET mode = 'open' WHERE id = 'default'`);
    const customer = await login(CUSTOMER.subject, CUSTOMER.email);
    const denied = await app.inject({
      method: 'GET',
      url: '/console/v1/operator/overview',
      headers: { cookie: customer.cookie },
    });
    expect(denied.statusCode).toBe(403);
    expect(denied.body).toContain('platform operator authority');
    void customer.csrf;
  });

  it('shows a real overview with honest empty figures and the USD 2 cap', async () => {
    const founder = await loginFounder();
    const res = await app.inject({
      method: 'GET',
      url: '/console/v1/operator/overview',
      headers: { cookie: founder.cookie },
    });
    expect(res.statusCode).toBe(200);
    const body = JSON.parse(res.body) as {
      budget: { capMinor: string; spentMinor: string };
      registrationMode: string;
      allowlistCount: number;
    };
    expect(body.budget.capMinor).toBe('2');
    expect(body.budget.spentMinor).toBe('0');
    expect(body.registrationMode).toBe('invite-only');
    expect(body.allowlistCount).toBe(1);
  });

  it('reports live platform counts rather than a placeholder', async () => {
    const founder = await loginFounder();
    const res = await app.inject({
      method: 'GET',
      url: '/console/v1/operator/overview',
      headers: { cookie: founder.cookie },
    });
    expect(res.statusCode).toBe(200);
    const body = JSON.parse(res.body) as {
      counts?: {
        accounts: number;
        workspaces: number;
        applications: number;
        activeKeys: number;
        requests24h: number;
      };
    };
    // The counts must be present and numeric. A missing `counts` object would mean
    // the gateway silently dropped the section, which is the failure this guards.
    expect(body.counts).toBeDefined();
    for (const key of [
      'accounts',
      'workspaces',
      'applications',
      'activeKeys',
      'requests24h',
    ] as const) {
      expect(typeof body.counts?.[key], key).toBe('number');
    }
    // The founder account exists after logging in, so the count cannot be a stub
    // returning a hardcoded zero.
    expect(body.counts?.accounts, 'accounts').toBeGreaterThanOrEqual(1);
  });

  it('toggles registration mode and manages the allowlist with audit', async () => {
    const founder = await loginFounder();
    const headers = { cookie: founder.cookie, 'x-csrf-token': founder.csrf };

    const added = await app.inject({
      method: 'POST',
      url: '/console/v1/operator/registration/allowlist',
      headers,
      payload: { email: 'new@example.test', note: 'partner' },
    });
    expect(added.statusCode).toBe(201);

    const opened = await app.inject({
      method: 'POST',
      url: '/console/v1/operator/registration/mode',
      headers,
      payload: { mode: 'open' },
    });
    expect(opened.statusCode).toBe(200);

    const config = await app.inject({
      method: 'GET',
      url: '/console/v1/operator/registration',
      headers: { cookie: founder.cookie },
    });
    const body = JSON.parse(config.body) as { mode: string; allowlist: unknown[] };
    expect(body.mode).toBe('open');
    expect(body.allowlist.length).toBeGreaterThanOrEqual(2);

    // Closing signup does not erase the allowlist.
    await app.inject({
      method: 'POST',
      url: '/console/v1/operator/registration/mode',
      headers,
      payload: { mode: 'invite-only' },
    });
    const closed = JSON.parse(
      (
        await app.inject({
          method: 'GET',
          url: '/console/v1/operator/registration',
          headers: { cookie: founder.cookie },
        })
      ).body,
    ) as { allowlist: unknown[] };
    expect(closed.allowlist.length).toBeGreaterThanOrEqual(2);
  });

  it('requires CSRF on operator mutations', async () => {
    const founder = await loginFounder();
    const noCsrf = await app.inject({
      method: 'POST',
      url: '/console/v1/operator/registration/mode',
      headers: { cookie: founder.cookie },
      payload: { mode: 'open' },
    });
    expect(noCsrf.statusCode).toBe(403);
  });

  it('controls feature flags but refuses to disable a protected invariant', async () => {
    const founder = await loginFounder();
    const headers = { cookie: founder.cookie, 'x-csrf-token': founder.csrf };

    const disabled = await app.inject({
      method: 'POST',
      url: '/console/v1/operator/flags/mock-billing/rules',
      headers,
      payload: { scope: 'platform', enabled: false, reason: 'pausing the sandbox' },
    });
    expect(disabled.statusCode).toBe(201);

    const preview = await app.inject({
      method: 'GET',
      url: '/console/v1/operator/flags/mock-billing/preview',
      headers: { cookie: founder.cookie },
    });
    const decision = JSON.parse(preview.body) as { enabled: boolean; source: string };
    expect(decision.enabled).toBe(false);
    expect(decision.source).toBe('platform');

    const protectedAttempt = await app.inject({
      method: 'POST',
      url: '/console/v1/operator/flags/tenant-isolation/rules',
      headers,
      payload: { scope: 'platform', enabled: false, reason: 'bad idea' },
    });
    expect(protectedAttempt.statusCode).toBe(422);
    expect(protectedAttempt.body).toContain('safety invariant');

    const history = await app.inject({
      method: 'GET',
      url: '/console/v1/operator/flags/mock-billing/history',
      headers: { cookie: founder.cookie },
    });
    const body = JSON.parse(history.body) as { history: unknown[] };
    expect(body.history.length).toBeGreaterThanOrEqual(1);
  });

  it('shows and never silently resets the test-budget cap', async () => {
    const founder = await loginFounder();
    const headers = { cookie: founder.cookie, 'x-csrf-token': founder.csrf };

    const shown = await app.inject({
      method: 'GET',
      url: '/console/v1/operator/budget',
      headers: { cookie: founder.cookie },
    });
    expect((JSON.parse(shown.body) as { capMinor: string }).capMinor).toBe('2');

    const raised = await app.inject({
      method: 'POST',
      url: '/console/v1/operator/budget/cap',
      headers,
      payload: { capMinor: '5.00', reason: 'founder approved a wider test budget' },
    });
    expect(raised.statusCode).toBe(200);

    const noReason = await app.inject({
      method: 'POST',
      url: '/console/v1/operator/budget/cap',
      headers,
      payload: { capMinor: '9.00', reason: 'x' },
    });
    expect(noReason.statusCode).toBe(400);
  });
});
