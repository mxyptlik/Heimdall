import Fastify from 'fastify';
import { describe, expect, it, vi } from 'vitest';
import { registerConsoleAuthRoutes } from '../src/http/console-auth.js';
import { createIdentityService } from '../src/modules/identity/application/service.js';
import type { AccountRecord, IdentityStore } from '../src/modules/identity/adapters/postgres.js';

function harness() {
  const account: AccountRecord = {
    accountId: 'acc_password',
    primaryEmail: 'password@example.test',
    emailVerified: true,
    fullName: 'Password User',
    displayName: null,
    company: null,
    role: null,
    intendedUse: null,
    bio: null,
    status: 'active',
    createdAt: new Date(0),
    updatedAt: new Date(0),
  };
  const session = {
    sessionId: 'ses_password',
    accountId: account.accountId,
    csrfToken: 'csrf-test',
    expiresAt: new Date(Date.now() + 60000),
    revokedAt: null,
  };
  const store = {
    findLinkedAccount: vi.fn(async () => null),
    createLoginState: vi.fn(async () => undefined),
    claimLoginState: vi.fn(async () => null),
    upsertAccountFromIdentity: vi.fn(async () => ({ accountId: account.accountId, created: true })),
    createSession: vi.fn(async () => session),
    findActiveSession: vi.fn(async (token: string) =>
      token === 'password-session-token' ? session : null,
    ),
    revokeSession: vi.fn(async () => true),
    listSessions: vi.fn(async () => []),
    revokeSessionById: vi.fn(async () => false),
    getAccount: vi.fn(async (): Promise<AccountRecord | null> => account),
    updateAccount: vi.fn(async () => account),
  } satisfies IdentityStore;
  const service = createIdentityService({ store, redirectUri: '', cookieSecure: false });
  return { store, service, account };
}

describe('password-only session service', () => {
  it('verifies existing sessions without configuring an OIDC adapter', async () => {
    const { service, store } = harness();
    expect((await service.verifySession('password-session-token')).ok).toBe(true);
    expect((await service.verifySession('wrong-token')).ok).toBe(false);
    expect((await service.verifySession(undefined)).ok).toBe(false);
    expect((await service.startLogin({})).ok).toBe(false);
    expect((await service.completeLogin({ code: 'code', state: 'state' })).ok).toBe(false);
    expect(store.createLoginState).not.toHaveBeenCalled();
    expect(store.claimLoginState).not.toHaveBeenCalled();
  });

  it('keeps account suspension checks in the common session verifier', async () => {
    const { service, store, account } = harness();
    store.getAccount.mockResolvedValue({ ...account, status: 'suspended' });
    const result = await service.verifySession('password-session-token');
    expect(result.ok).toBe(false);
    if (!result.ok) expect(result.error.code).toBe('FORBIDDEN');
  });

  it('serves console reads with a password session and enforces authentication and CSRF', async () => {
    const { service } = harness();
    const app = Fastify();
    registerConsoleAuthRoutes(app, {
      service,
      cookieSecure: false,
      federatedLoginEnabled: false,
      emailDeliveryMode: 'console',
    });
    try {
      const methods = await app.inject('/console/v1/auth/methods');
      expect(methods.headers['cache-control']).toBe('no-store');
      expect(methods.json()).toEqual({ password: false, google: false, emailDelivery: 'console' });
      expect((await app.inject('/console/v1/session')).statusCode).toBe(401);
      const profile = await app.inject({
        url: '/console/v1/profile',
        headers: { cookie: 'heimdall_session=password-session-token' },
      });
      expect(profile.statusCode).toBe(200);
      expect(profile.json().fullName).toBe('Password User');
      expect(
        (
          await app.inject({
            method: 'PATCH',
            url: '/console/v1/profile',
            headers: { cookie: 'heimdall_session=password-session-token' },
            payload: { fullName: 'Changed' },
          })
        ).statusCode,
      ).toBe(403);
      expect((await app.inject('/console/v1/auth/login')).statusCode).toBe(503);
    } finally {
      await app.close();
    }
  });

  it('exposes no configured secrets when all authentication is disabled', async () => {
    const app = Fastify();
    registerConsoleAuthRoutes(app, { cookieSecure: false });
    try {
      const response = await app.inject('/console/v1/auth/methods');
      expect(response.json()).toEqual({
        password: false,
        google: false,
        emailDelivery: 'disabled',
      });
      expect(response.statusCode).toBe(200);
    } finally {
      await app.close();
    }
  });
});
