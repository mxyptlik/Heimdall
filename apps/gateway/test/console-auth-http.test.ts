// FE015 console auth HTTP surface: login redirect, callback without token in
// the URL, session, CSRF-protected profile update and logout. Real PostgreSQL
// plus the deterministic local issuer.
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
import { databaseUrlFor, recreateDatabase, truncateAll } from './helpers/pg-test.js';

const DB_URL = process.env['TEST_DATABASE_URL'];
const describePg = DB_URL ? describe : describe.skip;
const MIGRATIONS_DIR = join(dirname(fileURLToPath(import.meta.url)), '..', 'migrations');

const ALICE = {
  provider: 'local-test',
  subject: 'local|alice',
  email: 'alice@example.test',
  emailVerified: true,
  fullName: 'Alice Example',
};

const STUB_ROUTE_DEPS = {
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
} as never;

describePg('console auth http', () => {
  let pool: pg.Pool;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_console_auth');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_console_auth'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
  });

  async function server() {
    const issuer = createLocalTestIssuer([ALICE]);
    const service = createIdentityService({
      store: createIdentityStore(pool),
      oidc: issuer,
      redirectUri: 'https://console.test/console/v1/auth/callback',
      cookieSecure: false,
    });
    const app = await createGatewayServer({
      routeDeps: STUB_ROUTE_DEPS,
      identity: { service, cookieSecure: false },
    });
    return { app, issuer };
  }

  function cookieFrom(setCookie: string | string[] | undefined): string {
    const value = Array.isArray(setCookie) ? (setCookie[0] as string) : (setCookie as string);
    return value.split(';')[0] as string;
  }

  async function login(app: Awaited<ReturnType<typeof server>>) {
    const start = await app.app.inject({
      method: 'GET',
      url: '/console/v1/auth/login?returnTo=/console/overview&redirectUri=https%3A%2F%2Fevil.example%2Fcallback',
    });
    expect([301, 302, 303, 307]).toContain(start.statusCode);
    const authorize = new URL(start.headers['location'] as string);
    const state = authorize.searchParams.get('state') as string;
    const code = app.issuer.grantCode({
      subject: ALICE.subject,
      nonce: authorize.searchParams.get('nonce') as string,
      codeChallenge: authorize.searchParams.get('code_challenge') as string,
      redirectUri: authorize.searchParams.get('redirect_uri') as string,
    });
    const callback = await app.app.inject({
      method: 'GET',
      url: `/console/v1/auth/callback?state=${encodeURIComponent(state)}&code=${encodeURIComponent(code)}`,
    });
    return {
      start,
      callback,
      location: callback.headers['location'] as string,
      cookie: cookieFrom(callback.headers['set-cookie']),
    };
  }

  it('redirects to the issuer, then to the return path without a token in the URL', async () => {
    const app = await server();
    const { start, callback, location, cookie } = await login(app);
    expect(start.headers['location']).toContain('local-issuer.test/authorize');
    expect(new URL(start.headers['location'] as string).searchParams.get('redirect_uri')).toBe(
      'https://console.test/console/v1/auth/callback',
    );
    expect(callback.statusCode).toBeGreaterThanOrEqual(300);
    expect(location).toBe('/console/overview');
    expect(location).not.toContain('token');
    expect(cookie).toMatch(/^heimdall_session=/);
    await app.app.close();
  });

  it('serves the session context and protects profile updates with CSRF', async () => {
    const app = await server();
    const { cookie } = await login(app);
    const unauth = await app.app.inject({ method: 'GET', url: '/console/v1/session' });
    expect(unauth.statusCode).toBe(401);

    const session = await app.app.inject({
      method: 'GET',
      url: '/console/v1/session',
      headers: { cookie },
    });
    expect(session.statusCode).toBe(200);
    expect(session.headers['cache-control']).toBe('no-store');
    const body = JSON.parse(session.body) as {
      email: string;
      csrfToken: string;
      workspaces: unknown[];
    };
    expect(body.email).toBe(ALICE.email);
    expect(body.workspaces).toEqual([]);

    const noCsrf = await app.app.inject({
      method: 'PATCH',
      url: '/console/v1/profile',
      headers: { cookie },
      payload: { company: 'Acme' },
    });
    expect(noCsrf.statusCode).toBe(403);

    const withCsrf = await app.app.inject({
      method: 'PATCH',
      url: '/console/v1/profile',
      headers: { cookie, 'x-csrf-token': body.csrfToken },
      payload: { company: 'Acme', role: 'engineer' },
    });
    expect(withCsrf.statusCode).toBe(200);
    expect((JSON.parse(withCsrf.body) as { company: string }).company).toBe('Acme');
    await app.app.close();
  });

  it('logs out and rejects the revoked session', async () => {
    const app = await server();
    const { cookie } = await login(app);
    const session = JSON.parse(
      (await app.app.inject({ method: 'GET', url: '/console/v1/session', headers: { cookie } }))
        .body,
    ) as { csrfToken: string };
    const logout = await app.app.inject({
      method: 'POST',
      url: '/console/v1/auth/logout',
      headers: { cookie, 'x-csrf-token': session.csrfToken },
    });
    expect(logout.statusCode).toBe(200);
    expect(String(logout.headers['set-cookie'])).toContain('Max-Age=0');
    const after = await app.app.inject({
      method: 'GET',
      url: '/console/v1/session',
      headers: { cookie },
    });
    expect(after.statusCode).toBe(401);
    await app.app.close();
  });

  it('treats denied consent as a safe sign-in error, not a token leak', async () => {
    const app = await server();
    const denied = await app.app.inject({
      method: 'GET',
      url: '/console/v1/auth/callback?error=access_denied',
    });
    expect(denied.headers['location']).toBe('/signin?error=access_denied');
    expect(String(denied.headers['set-cookie'] ?? '')).not.toContain('heimdall_session=');
    await app.app.close();
  });

  it('rejects a replayed callback state', async () => {
    const app = await server();
    const { start } = await login(app);
    const authorize = new URL(start.headers['location'] as string);
    const state = authorize.searchParams.get('state') as string;
    const code = app.issuer.grantCode({
      subject: ALICE.subject,
      nonce: authorize.searchParams.get('nonce') as string,
      codeChallenge: authorize.searchParams.get('code_challenge') as string,
      redirectUri: authorize.searchParams.get('redirect_uri') as string,
    });
    const replay = await app.app.inject({
      method: 'GET',
      url: `/console/v1/auth/callback?state=${encodeURIComponent(state)}&code=${encodeURIComponent(code)}`,
    });
    expect(replay.headers['location']).toBe('/signin?error=login_failed');
    await app.app.close();
  });

  /*
   * The two console surfaces that had never been registered: the Models and Connections
   * pages called paths the gateway did not implement, so both screens answered 404 in a
   * browser while the API-key-keyed `/v1/models` route looked like coverage. These
   * assert the routes themselves — registration, session requirement, the exact response
   * contract and filter forwarding. `main.ts`'s real wiring is verified end-to-end
   * against the running server, which is where the gap actually was.
   */
  async function consoleServer(overrides: Record<string, unknown>) {
    const issuer = createLocalTestIssuer([ALICE]);
    const service = createIdentityService({
      store: createIdentityStore(pool),
      oidc: issuer,
      redirectUri: 'https://console.test/console/v1/auth/callback',
      cookieSecure: false,
    });
    const app = await createGatewayServer({
      routeDeps: STUB_ROUTE_DEPS,
      identity: { service, cookieSecure: false, ...overrides },
    });
    return { app, issuer };
  }

  it('serves the model browser in the contract shape, forwarding only known filters', async () => {
    const calls: { workspaceId: string; availability?: string; provider?: string }[] = [];
    const app = await consoleServer({
      models: {
        list: async (input: { workspaceId: string; availability?: string; provider?: string }) => {
          calls.push(input);
          return {
            ok: true as const,
            value: {
              models: [
                {
                  candidateId: 'cand_a',
                  availability: 'unknown',
                  unavailableReasons: ['fixture_record'],
                },
              ],
              catalogStatus: 'fixture',
              pagination: { limit: 200, total: 1, nextCursor: null },
            },
          };
        },
      },
    });

    const anonymous = await app.app.inject({
      method: 'GET',
      url: '/console/v1/workspaces/ws_1/models',
    });
    expect(anonymous.statusCode).toBe(401);

    const { cookie } = await login(app);
    const list = await app.app.inject({
      method: 'GET',
      url: '/console/v1/workspaces/ws_1/models?availability=available&provider=acme&unknown=ignored',
      headers: { cookie },
    });
    expect(list.statusCode).toBe(200);
    const body = JSON.parse(list.body) as Record<string, unknown>;
    // The console contract is `additionalProperties: false`, so the key set is the test.
    expect(Object.keys(body).sort()).toEqual(['catalogStatus', 'models', 'pagination']);
    expect(body['catalogStatus']).toBe('fixture');
    // Only documented filters reach the projection; `unknown` is dropped rather than
    // forwarded, so it cannot widen a result by being silently ignored downstream.
    expect(calls).toEqual([{ workspaceId: 'ws_1', availability: 'available', provider: 'acme' }]);
    await app.app.close();
  });

  it('maps a refused model browser onto that service error code, not onto a 500', async () => {
    const app = await consoleServer({
      models: {
        list: async () => ({
          ok: false as const,
          error: { code: 'FORBIDDEN', message: 'not a member of this workspace', retryable: false },
        }),
      },
    });
    const { cookie } = await login(app);
    const refused = await app.app.inject({
      method: 'GET',
      url: '/console/v1/workspaces/ws_1/models',
      headers: { cookie },
    });
    expect(refused.statusCode).toBe(403);
    expect(refused.body).toContain('not a member of this workspace');
    await app.app.close();
  });

  it('serves workspace connections to a session, keyed to that session, and never anonymously', async () => {
    const calls: { accountId: string; workspaceId: string }[] = [];
    const app = await consoleServer({
      connections: {
        list: async (input: { accountId: string; workspaceId: string }) => {
          calls.push(input);
          return { ok: true as const, value: [{ connectionId: 'conn_1' }] };
        },
      },
    });

    const anonymous = await app.app.inject({
      method: 'GET',
      url: '/console/v1/workspaces/ws_1/connections',
    });
    expect(anonymous.statusCode).toBe(401);

    const { cookie } = await login(app);
    const list = await app.app.inject({
      method: 'GET',
      url: '/console/v1/workspaces/ws_1/connections',
      headers: { cookie },
    });
    expect(list.statusCode).toBe(200);
    expect(JSON.parse(list.body)).toEqual({ connections: [{ connectionId: 'conn_1' }] });
    // The actor is the session's account, never anything the caller supplied.
    expect(calls).toHaveLength(1);
    expect(calls[0]?.workspaceId).toBe('ws_1');
    expect(typeof calls[0]?.accountId).toBe('string');
    expect(calls[0]?.accountId.length).toBeGreaterThan(0);
    await app.app.close();
  });
});
