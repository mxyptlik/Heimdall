// Identity application service (FE015): login start/callback, session lifecycle
// and the Heimdall-owned profile. IdP credentials never reach this layer.
import {
  SESSION_TTL_MS,
  clearSessionCookie,
  createNonce,
  createPkcePair,
  createState,
  generateSessionToken,
  sanitizeReturnTo,
  serializeSessionCookie,
  type VerifiedIdentity,
} from '../domain/identity.js';
import type { OidcPort } from '../adapters/oidc.js';
import type {
  AccountRecord,
  IdentityStore,
  ProfilePatch,
  SessionRecord,
} from '../adapters/postgres.js';
import { IdentityLinkConflictError } from '../adapters/postgres.js';

export type IdentityErrorCode =
  | 'UNAUTHENTICATED'
  | 'SESSION_EXPIRED'
  | 'IDENTITY_PROVIDER_UNAVAILABLE'
  | 'FORBIDDEN'
  | 'INVALID_REQUEST'
  | 'CONFLICT'
  | 'STALE_REVISION'
  | 'NOT_FOUND';

export interface IdentityError {
  readonly code: IdentityErrorCode;
  readonly message: string;
  readonly retryable: boolean;
}

export type IdentityResult<T> =
  | { readonly ok: true; readonly value: T }
  | { readonly ok: false; readonly error: IdentityError };

function fail<T>(code: IdentityErrorCode, message: string): IdentityResult<T> {
  return { ok: false, error: { code, message, retryable: code === 'CONFLICT' } };
}

/** Shared failure constructor for identity/workspace services. */
export function identityFail<T>(code: IdentityErrorCode, message: string): IdentityResult<T> {
  return fail(code, message);
}

export interface IdentityServiceDeps {
  readonly store: IdentityStore;
  /** Absent for password-only deployments; session verification remains available. */
  readonly oidc?: OidcPort;
  readonly redirectUri: string;
  readonly callbackUri?: string;
  readonly cookieSecure: boolean;
  readonly allowedReturnOrigins?: readonly string[];
  /**
   * Admission gate (FE071). Called at verified bootstrap with the IdP-verified
   * address. Absent means admission is not enforced here (development wiring);
   * production always supplies it so a user created directly in the IdP cannot
   * bypass the gate.
   */
  readonly decideAdmission?:
    | ((email: string, verified: boolean) => Promise<{ admitted: boolean; reason: string }>)
    | undefined;
  readonly now?: () => number;
}

export interface StartedLogin {
  readonly authorizeUrl: string;
  readonly state: string;
}

export interface CompletedLogin {
  readonly token: string;
  readonly csrfToken: string;
  readonly returnTo: string;
  readonly accountId: string;
  readonly expiresAtMs: number;
  readonly setCookie: string;
}

export interface SessionView {
  readonly sessionId: string;
  readonly accountId: string;
  readonly csrfToken: string;
  readonly expiresAt: Date;
  readonly account: AccountRecord;
}

export interface IdentityService {
  startLogin(input: { returnTo?: unknown }): Promise<IdentityResult<StartedLogin>>;
  completeLogin(input: {
    state: string;
    code: string;
    redirectUri?: string;
    userAgent?: string;
    ipHash?: string;
  }): Promise<IdentityResult<CompletedLogin>>;
  verifySession(token: string | undefined): Promise<IdentityResult<SessionView>>;
  logout(
    token: string | undefined,
  ): Promise<IdentityResult<{ revoked: boolean; clearCookie: string }>>;
  getProfile(accountId: string): Promise<IdentityResult<AccountRecord>>;
  updateProfile(accountId: string, patch: ProfilePatch): Promise<IdentityResult<AccountRecord>>;
  /** The caller's own live sessions (FE050). */
  listSessions(accountId: string): Promise<
    IdentityResult<
      {
        sessionId: string;
        createdAt: string;
        expiresAt: string;
        lastSeenAt: string;
        userAgent: string | null;
      }[]
    >
  >;
  /** Revoke one of the caller's own sessions; a foreign id is NOT_FOUND. */
  revokeSessionById(
    accountId: string,
    sessionId: string,
  ): Promise<IdentityResult<{ revoked: boolean }>>;
}

export function createIdentityService(deps: IdentityServiceDeps): IdentityService {
  const now = deps.now ?? Date.now;
  const allowedOrigins = deps.allowedReturnOrigins ?? [];

  return {
    async startLogin(input) {
      if (!deps.oidc)
        return fail('IDENTITY_PROVIDER_UNAVAILABLE', 'Federated sign-in is not configured');
      const returnTo = sanitizeReturnTo(input.returnTo, allowedOrigins);
      const state = createState();
      const nonce = createNonce();
      const pkce = createPkcePair();
      const startedAt = now();
      const redirectUri = deps.redirectUri;
      await deps.store.createLoginState({
        state,
        provider: deps.oidc.provider,
        nonce,
        codeVerifier: pkce.verifier,
        returnTo,
        expiresAt: new Date(startedAt + 10 * 60 * 1000),
      });
      let authorizeUrl: string;
      try {
        authorizeUrl = await deps.oidc.authorizeUrl({
          state,
          nonce,
          codeChallenge: pkce.challenge,
          redirectUri: deps.callbackUri ?? redirectUri,
        });
      } catch {
        return fail('IDENTITY_PROVIDER_UNAVAILABLE', 'identity provider is unavailable');
      }
      return {
        ok: true,
        value: {
          state,
          authorizeUrl,
        },
      };
    },

    async completeLogin(input) {
      if (!deps.oidc)
        return fail('IDENTITY_PROVIDER_UNAVAILABLE', 'Federated sign-in is not configured');
      const startedAt = now();
      const state = await deps.store.claimLoginState(input.state, startedAt);
      if (!state) return fail('INVALID_REQUEST', 'login state is unknown, expired or already used');
      const redirectUri = input.redirectUri ?? deps.callbackUri ?? deps.redirectUri;
      const exchange = await deps.oidc.exchangeAndVerify({
        code: input.code,
        codeVerifier: state.codeVerifier,
        nonce: state.nonce,
        redirectUri,
        nowMs: startedAt,
      });
      if (!exchange.ok) {
        return fail(
          exchange.code === 'access_denied' ? 'FORBIDDEN' : 'UNAUTHENTICATED',
          exchange.message,
        );
      }
      const identity: VerifiedIdentity = exchange.identity;
      if (!identity.emailVerified) {
        return fail('FORBIDDEN', 'the identity provider has not verified this email address');
      }
      // Admission controls registration, not subsequent sign-ins. Check the
      // stable provider subject before deciding whether this is a new account.
      const linkedAccount = await deps.store.findLinkedAccount(identity);
      if (!linkedAccount && deps.decideAdmission) {
        const admission = await deps.decideAdmission(identity.email, identity.emailVerified);
        if (!admission.admitted) return fail('FORBIDDEN', admission.reason);
      }
      let accountId: string;
      try {
        ({ accountId } = await deps.store.upsertAccountFromIdentity(identity, startedAt));
      } catch (error) {
        if (error instanceof IdentityLinkConflictError) return fail('CONFLICT', error.message);
        throw error;
      }
      const account = await deps.store.getAccount(accountId);
      if (!account) return fail('NOT_FOUND', 'account disappeared during login');
      if (account.status !== 'active') return fail('FORBIDDEN', `account is ${account.status}`);
      const token = generateSessionToken();
      const csrfToken = generateSessionToken();
      const expiresAtMs = startedAt + SESSION_TTL_MS;
      await deps.store.createSession({
        accountId,
        token,
        csrfToken,
        nowMs: startedAt,
        expiresAtMs,
        ...(input.userAgent === undefined ? {} : { userAgent: input.userAgent }),
        ...(input.ipHash === undefined ? {} : { ipHash: input.ipHash }),
      });
      return {
        ok: true,
        value: {
          token,
          csrfToken,
          returnTo: state.returnTo,
          accountId,
          expiresAtMs,
          setCookie: serializeSessionCookie(token, {
            secure: deps.cookieSecure,
            maxAgeSeconds: Math.floor(SESSION_TTL_MS / 1000),
          }),
        },
      };
    },

    async verifySession(token) {
      if (!token) return fail('UNAUTHENTICATED', 'no session cookie');
      const session: SessionRecord | null = await deps.store.findActiveSession(token, now());
      if (!session) return fail('SESSION_EXPIRED', 'session is expired or revoked');
      const account = await deps.store.getAccount(session.accountId);
      if (!account) return fail('UNAUTHENTICATED', 'account no longer exists');
      if (account.status !== 'active') return fail('FORBIDDEN', `account is ${account.status}`);
      return {
        ok: true,
        value: {
          sessionId: session.sessionId,
          accountId: session.accountId,
          csrfToken: session.csrfToken,
          expiresAt: session.expiresAt,
          account,
        },
      };
    },

    async logout(token) {
      const revoked = token ? await deps.store.revokeSession(token, now()) : false;
      return {
        ok: true,
        value: { revoked, clearCookie: clearSessionCookie({ secure: deps.cookieSecure }) },
      };
    },

    async getProfile(accountId) {
      const account = await deps.store.getAccount(accountId);
      if (!account) return fail('NOT_FOUND', 'account not found');
      return { ok: true, value: account };
    },

    async updateProfile(accountId, patch) {
      const account = await deps.store.updateAccount(accountId, patch, now());
      if (!account) return fail('NOT_FOUND', 'account not found');
      return { ok: true, value: account };
    },

    async listSessions(accountId) {
      const sessions = await deps.store.listSessions(accountId, now());
      return { ok: true, value: sessions };
    },

    async revokeSessionById(accountId, sessionId) {
      const revoked = await deps.store.revokeSessionById(accountId, sessionId, now());
      if (!revoked) return fail('NOT_FOUND', 'session not found');
      return { ok: true, value: { revoked: true } };
    },
  };
}
