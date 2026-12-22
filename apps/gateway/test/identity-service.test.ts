// FE015 identity/session tests: real PostgreSQL, deterministic local issuer,
// and unit tests for ID-token verification and production guards.
import { beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { createHash, generateKeyPairSync, sign } from 'node:crypto';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import pg from 'pg';
import { createPool } from '../src/platform/db.js';
import { migrateDatabase } from '../src/platform/migrate.js';
import { createIdentityStore } from '../src/modules/identity/adapters/postgres.js';
import {
  assertNonProduction,
  createLocalTestIssuer,
  createOidcAdapter,
  verifyIdToken,
} from '../src/modules/identity/adapters/oidc.js';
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

describe('identity-provider authorization failure', () => {
  it('returns a provider-unavailable result instead of an authentication failure', async () => {
    const service = createIdentityService({
      store: { createLoginState: async () => undefined } as never,
      oidc: {
        provider: 'test-oidc',
        kind: 'oidc',
        authorizeUrl: async () => {
          throw new Error('discovery unavailable');
        },
        exchangeAndVerify: async () => ({ ok: false, code: 'unused', message: 'unused' }),
      },
      redirectUri: 'https://console.test/callback',
      cookieSecure: true,
    });
    const result = await service.startLogin({ returnTo: '/console' });
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error.code).toBe('IDENTITY_PROVIDER_UNAVAILABLE');
  });
});

describePg('identity service', () => {
  let pool: pg.Pool;

  beforeAll(async () => {
    const adminPool = createPool(databaseUrlFor(DB_URL as string, 'postgres'), 1);
    try {
      await recreateDatabase(adminPool, 'heimdall_test_identity');
    } finally {
      await adminPool.end();
    }
    pool = createPool(databaseUrlFor(DB_URL as string, 'heimdall_test_identity'), 8);
    await migrateDatabase(pool, MIGRATIONS_DIR);
  }, 60000);

  beforeEach(async () => {
    await truncateAll(pool);
  });

  function harness(nowMs = 1_800_000_000_000) {
    const store = createIdentityStore(pool);
    const issuer = createLocalTestIssuer([ALICE]);
    let clock = nowMs;
    const service = createIdentityService({
      store,
      oidc: issuer,
      redirectUri: 'https://console.test/console/v1/auth/callback',
      cookieSecure: true,
      now: () => clock,
    });
    return { store, issuer, service, advance: (ms: number) => (clock += ms) };
  }

  async function login(h: ReturnType<typeof harness>, opts: { returnTo?: string } = {}) {
    const started = await h.service.startLogin({ returnTo: opts.returnTo ?? '/console/overview' });
    if (!started.ok) throw new Error('startLogin failed');
    // Extract the PKCE challenge the issuer recorded by reading the authorize URL.
    const url = new URL(started.value.authorizeUrl);
    const code = h.issuer.grantCode({
      subject: ALICE.subject,
      nonce: url.searchParams.get('nonce') as string,
      codeChallenge: url.searchParams.get('code_challenge') as string,
      redirectUri: url.searchParams.get('redirect_uri') as string,
    });
    return h.service.completeLogin({ state: started.value.state, code });
  }

  it('completes a login, issues a session cookie and resolves the profile', async () => {
    const h = harness();
    const completed = await login(h);
    expect(completed.ok).toBe(true);
    if (!completed.ok) return;
    expect(completed.value.returnTo).toBe('/console/overview');
    expect(completed.value.setCookie).toContain('HttpOnly');
    expect(completed.value.setCookie).toContain('SameSite=Lax');
    expect(completed.value.setCookie).toContain('Secure');
    expect(completed.value.setCookie).toContain('Path=/');
    expect(completed.value.setCookie).not.toContain(completed.value.csrfToken);

    const session = await h.service.verifySession(completed.value.token);
    expect(session.ok).toBe(true);
    if (!session.ok) return;
    expect(session.value.account.primaryEmail).toBe(ALICE.email);
    expect(session.value.account.emailVerified).toBe(true);
    expect(session.value.account.fullName).toBe('Alice Example');
  });

  it('rejects a replayed login state', async () => {
    const h = harness();
    const started = await h.service.startLogin({ returnTo: '/console' });
    if (!started.ok) throw new Error('startLogin failed');
    const url = new URL(started.value.authorizeUrl);
    const code = h.issuer.grantCode({
      subject: ALICE.subject,
      nonce: url.searchParams.get('nonce') as string,
      codeChallenge: url.searchParams.get('code_challenge') as string,
      redirectUri: url.searchParams.get('redirect_uri') as string,
    });
    const first = await h.service.completeLogin({ state: started.value.state, code });
    expect(first.ok).toBe(true);
    const replay = await h.service.completeLogin({ state: started.value.state, code });
    expect(replay.ok).toBe(false);
    if (replay.ok) return;
    expect(replay.error.code).toBe('INVALID_REQUEST');
  });

  it('rejects an expired login state', async () => {
    const h = harness();
    const started = await h.service.startLogin({ returnTo: '/console' });
    if (!started.ok) throw new Error('startLogin failed');
    h.advance(11 * 60 * 1000);
    const url = new URL(started.value.authorizeUrl);
    const code = h.issuer.grantCode({
      subject: ALICE.subject,
      nonce: url.searchParams.get('nonce') as string,
      codeChallenge: url.searchParams.get('code_challenge') as string,
      redirectUri: url.searchParams.get('redirect_uri') as string,
    });
    const expired = await h.service.completeLogin({ state: started.value.state, code });
    expect(expired.ok).toBe(false);
  });

  it('rejects a PKCE/nonce mismatch instead of trusting the code', async () => {
    const h = harness();
    const started = await h.service.startLogin({ returnTo: '/console' });
    if (!started.ok) throw new Error('startLogin failed');
    const url = new URL(started.value.authorizeUrl);
    const code = h.issuer.grantCode({
      subject: ALICE.subject,
      nonce: 'wrong-nonce',
      codeChallenge: url.searchParams.get('code_challenge') as string,
      redirectUri: url.searchParams.get('redirect_uri') as string,
    });
    const result = await h.service.completeLogin({ state: started.value.state, code });
    expect(result.ok).toBe(false);
    if (result.ok) return;
    expect(result.error.code).toBe('UNAUTHENTICATED');
  });

  it('sanitizes an unsafe return destination to /console', async () => {
    const h = harness();
    const completed = await login(h, { returnTo: 'https://evil.example/cb' });
    expect(completed.ok).toBe(true);
    if (!completed.ok) return;
    expect(completed.value.returnTo).toBe('/console');
  });

  it('rejects expired and revoked sessions', async () => {
    const h = harness();
    const completed = await login(h);
    if (!completed.ok) throw new Error('login failed');
    const token = completed.value.token;

    await h.service.logout(token);
    const revoked = await h.service.verifySession(token);
    expect(revoked.ok).toBe(false);
    if (!revoked.ok) expect(revoked.error.code).toBe('SESSION_EXPIRED');

    const second = await login(h);
    if (!second.ok) throw new Error('second login failed');
    h.advance(13 * 60 * 60 * 1000);
    const expired = await h.service.verifySession(second.value.token);
    expect(expired.ok).toBe(false);
    if (!expired.ok) expect(expired.error.code).toBe('SESSION_EXPIRED');
  });

  it('updates only optional profile fields', async () => {
    const h = harness();
    const completed = await login(h);
    if (!completed.ok) throw new Error('login failed');
    const updated = await h.service.updateProfile(completed.value.accountId, {
      company: 'Acme',
      role: 'engineer',
      bio: 'Builds things',
    });
    expect(updated.ok).toBe(true);
    if (!updated.ok) return;
    expect(updated.value.company).toBe('Acme');
    expect(updated.value.primaryEmail).toBe(ALICE.email);
    const cleared = await h.service.updateProfile(completed.value.accountId, { company: null });
    expect(cleared.ok && cleared.value.company === null).toBe(true);
  });

  it('links subsequent logins to the same account and keeps emails conservative', async () => {
    const h = harness();
    const first = await login(h);
    const second = await login(h);
    if (!first.ok || !second.ok) throw new Error('login failed');
    expect(second.value.accountId).toBe(first.value.accountId);

    const aliasIssuer = createLocalTestIssuer([
      { ...ALICE, subject: 'local|alice2', email: 'alice+tag@example.test' },
    ]);
    const aliasService = createIdentityService({
      store: createIdentityStore(pool),
      oidc: aliasIssuer,
      redirectUri: 'https://console.test/callback',
      cookieSecure: false,
    });
    const started = await aliasService.startLogin({ returnTo: '/console' });
    if (!started.ok) throw new Error('alias start failed');
    const url = new URL(started.value.authorizeUrl);
    const code = aliasIssuer.grantCode({
      subject: 'local|alice2',
      nonce: url.searchParams.get('nonce') as string,
      codeChallenge: url.searchParams.get('code_challenge') as string,
      redirectUri: url.searchParams.get('redirect_uri') as string,
    });
    const alias = await aliasService.completeLogin({ state: started.value.state, code });
    expect(alias.ok).toBe(true);
    if (!alias.ok) return;
    // A plus-tag is a different address; it must not silently merge accounts.
    expect(alias.value.accountId).not.toBe(first.value.accountId);
  });

  it('refuses to link a different provider subject by matching email alone', async () => {
    const h = harness();
    const first = await login(h);
    if (!first.ok) throw new Error('first login failed');

    const otherIssuer = createLocalTestIssuer([
      { ...ALICE, provider: 'other', subject: 'other|alice' },
    ]);
    const otherService = createIdentityService({
      store: createIdentityStore(pool),
      oidc: otherIssuer,
      redirectUri: 'https://console.test/callback',
      cookieSecure: false,
    });
    const started = await otherService.startLogin({ returnTo: '/console' });
    if (!started.ok) throw new Error('second provider login did not start');
    const url = new URL(started.value.authorizeUrl);
    const code = otherIssuer.grantCode({
      subject: 'other|alice',
      nonce: url.searchParams.get('nonce') as string,
      codeChallenge: url.searchParams.get('code_challenge') as string,
      redirectUri: url.searchParams.get('redirect_uri') as string,
    });
    const result = await otherService.completeLogin({ state: started.value.state, code });
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error.code).toBe('CONFLICT');
  });

  it('rejects unverified identities before creating an account', async () => {
    const issuer = createLocalTestIssuer([
      { ...ALICE, subject: 'local|unverified', emailVerified: false },
    ]);
    const service = createIdentityService({
      store: createIdentityStore(pool),
      oidc: issuer,
      redirectUri: 'https://console.test/callback',
      cookieSecure: false,
    });
    const started = await service.startLogin({ returnTo: '/console' });
    if (!started.ok) throw new Error('login did not start');
    const url = new URL(started.value.authorizeUrl);
    const code = issuer.grantCode({
      subject: 'local|unverified',
      nonce: url.searchParams.get('nonce') as string,
      codeChallenge: url.searchParams.get('code_challenge') as string,
      redirectUri: url.searchParams.get('redirect_uri') as string,
    });
    const result = await service.completeLogin({ state: started.value.state, code });
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error.code).toBe('FORBIDDEN');
    const createdAccounts = await pool.query(
      `SELECT 1 FROM identity.accounts WHERE primary_email = $1`,
      [ALICE.email],
    );
    expect(createdAccounts.rows).toHaveLength(0);
  });

  it('does not apply invite-only admission to an existing linked identity', async () => {
    const h = harness();
    const first = await login(h);
    if (!first.ok) throw new Error('first login failed');
    const existingLogin = createIdentityService({
      store: h.store,
      oidc: h.issuer,
      redirectUri: 'https://console.test/callback',
      cookieSecure: false,
      decideAdmission: async () => ({ admitted: false, reason: 'registration is closed' }),
    });
    const started = await existingLogin.startLogin({ returnTo: '/console' });
    if (!started.ok) throw new Error('existing account login did not start');
    const url = new URL(started.value.authorizeUrl);
    const code = h.issuer.grantCode({
      subject: ALICE.subject,
      nonce: url.searchParams.get('nonce') as string,
      codeChallenge: url.searchParams.get('code_challenge') as string,
      redirectUri: url.searchParams.get('redirect_uri') as string,
    });
    const result = await existingLogin.completeLogin({ state: started.value.state, code });
    expect(result.ok).toBe(true);
  });
});

describe('OIDC discovery', () => {
  it('redirects to the authorization endpoint returned by discovery', async () => {
    const endpoint = 'https://login.example.test/realms/heimdall/protocol/openid-connect/auth';
    const adapter = createOidcAdapter(
      {
        issuer: 'https://login.example.test/realms/heimdall',
        clientId: 'heimdall-web',
        redirectUri: 'https://console.example.test/console/v1/auth/callback',
      },
      async () =>
        new Response(
          JSON.stringify({
            authorization_endpoint: endpoint,
            token_endpoint: 'https://login.example.test/token',
            jwks_uri: 'https://login.example.test/keys',
          }),
          { status: 200, headers: { 'content-type': 'application/json' } },
        ),
    );
    const url = new URL(
      await adapter.authorizeUrl({
        state: 'state',
        nonce: 'nonce',
        codeChallenge: 'challenge',
        redirectUri: 'https://console.example.test/console/v1/auth/callback',
      }),
    );
    expect(url.origin + url.pathname).toBe(endpoint);
    expect(url.searchParams.get('state')).toBe('state');
    expect(url.searchParams.get('code_challenge_method')).toBe('S256');
  });

  it('rejects an insecure discovered endpoint for an HTTPS issuer', async () => {
    const adapter = createOidcAdapter(
      {
        issuer: 'https://login.example.test/realm',
        clientId: 'heimdall-web',
        redirectUri: 'https://console.example.test/callback',
      },
      async () =>
        new Response(
          JSON.stringify({
            authorization_endpoint: 'http://login.example.test/authorize',
            token_endpoint: 'https://login.example.test/token',
            jwks_uri: 'https://login.example.test/keys',
          }),
          { status: 200 },
        ),
    );
    await expect(
      adapter.authorizeUrl({
        state: 'state',
        nonce: 'nonce',
        codeChallenge: 'challenge',
        redirectUri: 'https://console.example.test/callback',
      }),
    ).rejects.toThrow('must use HTTPS');
  });
});

describe('id token verification', () => {
  const { privateKey, publicKey } = generateKeyPairSync('rsa', { modulusLength: 2048 });
  const jwk = { ...publicKey.export({ format: 'jwk' }), kid: 'test-key', alg: 'RS256', use: 'sig' };
  const issuer = 'https://issuer.test';
  const audience = 'client-id';
  const nonce = 'nonce-123';

  function mint(claims: Record<string, unknown>): string {
    const header = Buffer.from(
      JSON.stringify({ alg: 'RS256', kid: 'test-key', typ: 'JWT' }),
    ).toString('base64url');
    const payload = Buffer.from(
      JSON.stringify({
        iss: issuer,
        aud: audience,
        nonce,
        exp: Math.floor(Date.now() / 1000) + 600,
        sub: 's1',
        email: 'a@b.test',
        email_verified: true,
        name: 'A',
        ...claims,
      }),
    ).toString('base64url');
    const signature = sign('RSA-SHA256', Buffer.from(`${header}.${payload}`), privateKey).toString(
      'base64url',
    );
    return `${header}.${payload}.${signature}`;
  }

  it('accepts a correctly signed token and rejects tampering', () => {
    const good = verifyIdToken(mint({}), {
      issuer,
      audience,
      nonce,
      jwks: [jwk],
      nowMs: Date.now(),
    });
    expect(good.ok).toBe(true);

    const tampered = mint({}).split('.');
    const badSignature = `${tampered[0]}.${tampered[1]}.${Buffer.from('nope').toString('base64url')}`;
    expect(
      verifyIdToken(badSignature, { issuer, audience, nonce, jwks: [jwk], nowMs: Date.now() }).ok,
    ).toBe(false);
  });

  it('rejects a wrong nonce, audience, issuer and expired token', () => {
    const base = { issuer, audience, nonce, jwks: [jwk], nowMs: Date.now() };
    expect(verifyIdToken(mint({ nonce: 'other' }), base).ok).toBe(false);
    expect(verifyIdToken(mint({ aud: 'other' }), base).ok).toBe(false);
    expect(verifyIdToken(mint({ iss: 'https://other.test' }), base).ok).toBe(false);
    const expired = mint({ exp: Math.floor(Date.now() / 1000) - 3600 });
    expect(verifyIdToken(expired, base).ok).toBe(false);
  });

  it('refuses the local test issuer in production', () => {
    const issuer = createLocalTestIssuer([ALICE]);
    expect(() => assertNonProduction(issuer, 'production')).toThrow(/not allowed in production/);
    expect(() => assertNonProduction(issuer, 'development')).not.toThrow();
  });
});

describe('session token hashing', () => {
  it('stores only a digest and compares in constant time', async () => {
    const { hashToken, constantTimeEqual, generateSessionToken } = await import(
      '../src/modules/identity/public.js'
    );
    const token = generateSessionToken();
    expect(token).not.toBe(hashToken(token));
    expect(hashToken(token)).toHaveLength(64);
    expect(constantTimeEqual(hashToken(token), hashToken(token))).toBe(true);
    expect(constantTimeEqual('a', 'ab')).toBe(false);
    // PKCE challenge is derived, never the verifier itself.
    const { createPkcePair } = await import('../src/modules/identity/public.js');
    const pkce = createPkcePair();
    expect(pkce.challenge).toBe(
      createHash('sha256').update(pkce.verifier, 'ascii').digest('base64url'),
    );
  });
});
