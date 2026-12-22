import {
  randomBytes,
  randomInt,
  scrypt as scryptCallback,
  timingSafeEqual,
  createHmac,
} from 'node:crypto';
import { promisify } from 'node:util';
import {
  generateSessionToken,
  SESSION_TTL_MS,
  serializeSessionCookie,
} from '../domain/identity.js';
import type { AccountRecord, IdentityStore } from '../adapters/postgres.js';

const scrypt = promisify(scryptCallback) as (
  password: string,
  salt: Buffer,
  keyLength: number,
  options: { N: number; r: number; p: number; maxmem: number },
) => Promise<Buffer>;
const KEY_BYTES = 64;
const CHALLENGE_TTL_MS = 10 * 60 * 1000;
export type ChallengePurpose = 'verify-email' | 'password-recovery';

export interface PasswordAuthStore {
  createRegistration(input: {
    email: string;
    fullName: string;
    company?: string;
    role?: string;
    intendedUse?: string;
    bio?: string;
    passwordHash: string;
    nowMs: number;
  }): Promise<{ accountId: string; account: AccountRecord }>;
  findPasswordAccount(
    email: string,
  ): Promise<{ accountId: string; passwordHash: string; account: AccountRecord } | null>;
  setPassword(accountId: string, passwordHash: string, nowMs: number): Promise<void>;
  createChallenge(input: {
    accountId: string;
    purpose: ChallengePurpose;
    digest: string;
    expiresAtMs: number;
    nowMs: number;
  }): Promise<boolean>;
  verifyChallenge(input: {
    accountId: string;
    purpose: ChallengePurpose;
    digest: string;
    nowMs: number;
  }): Promise<boolean>;
  consumeChallenge(input: {
    accountId: string;
    purpose: ChallengePurpose;
    digest: string;
    nowMs: number;
  }): Promise<boolean>;
  verifyEmail(accountId: string, nowMs: number): Promise<AccountRecord | null>;
  consumeRecoveryAndSetPassword(input: {
    accountId: string;
    purpose: ChallengePurpose;
    digest: string;
    passwordHash: string;
    nowMs: number;
  }): Promise<boolean>;
  revokeSessions(accountId: string, nowMs: number): Promise<void>;
}

export type ChallengeDelivery = (input: {
  email: string;
  purpose: ChallengePurpose;
  code: string;
}) => Promise<void>;

export interface PasswordAuthDeps {
  readonly store: PasswordAuthStore;
  readonly identityStore: IdentityStore;
  readonly challengeSecret: string;
  readonly cookieSecure: boolean;
  readonly decideAdmission: (
    email: string,
    verified: boolean,
  ) => Promise<{ admitted: boolean; reason: string }>;
  readonly deliver: ChallengeDelivery;
  readonly now?: () => number;
}

export type PasswordAuthResult<T> =
  | { ok: true; value: T }
  | { ok: false; code: 'INVALID' | 'CONFLICT' | 'FORBIDDEN' | 'UNAVAILABLE'; message: string };
const fail = <T>(
  code: 'INVALID' | 'CONFLICT' | 'FORBIDDEN' | 'UNAVAILABLE',
  message: string,
): PasswordAuthResult<T> => ({ ok: false, code, message });
const emailValid = (email: string) =>
  email.length <= 254 && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email);

export function validatePassword(password: string): string | undefined {
  if (password.length < 12) return 'password must be at least 12 characters';
  if (password.length > 128) return 'password must be at most 128 characters';
  return undefined;
}

export async function hashPassword(password: string): Promise<string> {
  const salt = randomBytes(16);
  const derived = (await scrypt(password, salt, KEY_BYTES, {
    N: 1 << 15,
    r: 8,
    p: 1,
    maxmem: 64 * 1024 * 1024,
  })) as Buffer;
  return `scrypt$32768$8$1$${salt.toString('base64url')}$${derived.toString('base64url')}`;
}

export async function verifyPassword(password: string, encoded: string): Promise<boolean> {
  const [kind, n, r, p, saltText, digestText] = encoded.split('$');
  if (kind !== 'scrypt' || n !== '32768' || r !== '8' || p !== '1' || !saltText || !digestText)
    return false;
  try {
    const salt = Buffer.from(saltText, 'base64url');
    const expected = Buffer.from(digestText, 'base64url');
    const actual = (await scrypt(password, salt, expected.length, {
      N: 1 << 15,
      r: 8,
      p: 1,
      maxmem: 64 * 1024 * 1024,
    })) as Buffer;
    return expected.length === actual.length && timingSafeEqual(expected, actual);
  } catch {
    return false;
  }
}

export function createPasswordAuth(deps: PasswordAuthDeps) {
  const now = deps.now ?? Date.now;
  const digest = (purpose: ChallengePurpose, accountId: string, code: string) =>
    createHmac('sha256', deps.challengeSecret)
      .update(`${purpose}\0${accountId}\0${code}`)
      .digest('hex');
  async function issue(
    accountId: string,
    email: string,
    purpose: ChallengePurpose,
  ): Promise<boolean> {
    const at = now();
    const code = String(randomInt(0, 1_000_000)).padStart(6, '0');
    const created = await deps.store.createChallenge({
      accountId,
      purpose,
      digest: digest(purpose, accountId, code),
      expiresAtMs: at + CHALLENGE_TTL_MS,
      nowMs: at,
    });
    if (!created) return false;
    await deps.deliver({ email, purpose, code });
    return true;
  }
  async function session(accountId: string, userAgent?: string) {
    const at = now();
    const token = generateSessionToken();
    const csrfToken = generateSessionToken();
    const expiresAtMs = at + SESSION_TTL_MS;
    await deps.identityStore.createSession({
      accountId,
      token,
      csrfToken,
      nowMs: at,
      expiresAtMs,
      ...(userAgent === undefined ? {} : { userAgent }),
    });
    return {
      setCookie: serializeSessionCookie(token, {
        secure: deps.cookieSecure,
        maxAgeSeconds: Math.floor(SESSION_TTL_MS / 1000),
      }),
      csrfToken,
      expiresAt: new Date(expiresAtMs).toISOString(),
    };
  }
  return {
    async register(input: {
      email: string;
      password: string;
      fullName: string;
      company?: string;
      role?: string;
      intendedUse?: string;
      bio?: string;
    }) {
      const email = input.email.trim().toLowerCase();
      if (!emailValid(email) || !input.fullName.trim() || input.fullName.trim().length > 160)
        return fail('INVALID', 'valid email and full name are required');
      const passwordError = validatePassword(input.password);
      if (passwordError) return fail('INVALID', passwordError);
      try {
        const admitted = await deps.decideAdmission(email, true);
        if (!admitted.admitted) return fail('FORBIDDEN', admitted.reason);
        const passwordHash = await hashPassword(input.password);
        const created = await deps.store.createRegistration({
          ...input,
          email,
          fullName: input.fullName.trim(),
          passwordHash,
          nowMs: now(),
        });
        await issue(created.accountId, email, 'verify-email');
        return { ok: true as const, value: { verificationRequired: true } };
      } catch (error) {
        if ((error as { code?: string }).code === '23505')
          return fail('CONFLICT', 'an account already exists for this email');
        throw error;
      }
    },
    async verifyEmail(input: { email: string; code: string; userAgent?: string }) {
      const account = await deps.store.findPasswordAccount(input.email.trim().toLowerCase());
      if (!account || account.account.emailVerified || !/^\d{6}$/.test(input.code))
        return fail<{ setCookie: string; csrfToken: string; expiresAt: string }>(
          'INVALID',
          'invalid or expired verification code',
        );
      const valid = await deps.store.consumeChallenge({
        accountId: account.accountId,
        purpose: 'verify-email',
        digest: digest('verify-email', account.accountId, input.code),
        nowMs: now(),
      });
      if (!valid)
        return fail<{ setCookie: string; csrfToken: string; expiresAt: string }>(
          'INVALID',
          'invalid or expired verification code',
        );
      const verified = await deps.store.verifyEmail(account.accountId, now());
      if (!verified)
        return fail<{ setCookie: string; csrfToken: string; expiresAt: string }>(
          'INVALID',
          'account could not be verified',
        );
      const admitted = await deps.decideAdmission(verified.primaryEmail, true);
      if (!admitted.admitted)
        return fail<{ setCookie: string; csrfToken: string; expiresAt: string }>(
          'FORBIDDEN',
          admitted.reason,
        );
      if (verified.status !== 'active')
        return fail<{ setCookie: string; csrfToken: string; expiresAt: string }>(
          'FORBIDDEN',
          'account is not active',
        );
      return { ok: true as const, value: await session(account.accountId, input.userAgent) };
    },
    async resendVerification(emailInput: string) {
      const account = await deps.store.findPasswordAccount(emailInput.trim().toLowerCase());
      if (account && !account.account.emailVerified)
        await issue(account.accountId, account.account.primaryEmail, 'verify-email');
      return { ok: true as const, value: { accepted: true } };
    },
    async login(input: { email: string; password: string; userAgent?: string }) {
      const account = await deps.store.findPasswordAccount(input.email.trim().toLowerCase());
      if (!account || !(await verifyPassword(input.password, account.passwordHash)))
        return fail<{ setCookie: string; csrfToken: string; expiresAt: string }>(
          'INVALID',
          'email or password is incorrect',
        );
      if (!account.account.emailVerified)
        return fail<{ setCookie: string; csrfToken: string; expiresAt: string }>(
          'FORBIDDEN',
          'verify your email before signing in',
        );
      const admitted = await deps.decideAdmission(account.account.primaryEmail, true);
      if (!admitted.admitted)
        return fail<{ setCookie: string; csrfToken: string; expiresAt: string }>(
          'FORBIDDEN',
          admitted.reason,
        );
      if (account.account.status !== 'active')
        return fail<{ setCookie: string; csrfToken: string; expiresAt: string }>(
          'FORBIDDEN',
          'account is not active',
        );
      return { ok: true as const, value: await session(account.accountId, input.userAgent) };
    },
    async requestRecovery(emailInput: string) {
      const account = await deps.store.findPasswordAccount(emailInput.trim().toLowerCase());
      if (account?.account.emailVerified)
        await issue(account.accountId, account.account.primaryEmail, 'password-recovery');
      return { ok: true as const, value: { accepted: true } };
    },
    async resetPassword(input: { email: string; code: string; password: string }) {
      const passwordError = validatePassword(input.password);
      if (passwordError) return fail('INVALID', passwordError);
      const account = await deps.store.findPasswordAccount(input.email.trim().toLowerCase());
      if (!account || !/^\d{6}$/.test(input.code))
        return fail('INVALID', 'invalid or expired recovery code');
      const passwordHash = await hashPassword(input.password);
      const changed = await deps.store.consumeRecoveryAndSetPassword({
        accountId: account.accountId,
        purpose: 'password-recovery',
        digest: digest('password-recovery', account.accountId, input.code),
        passwordHash,
        nowMs: now(),
      });
      if (!changed) return fail('INVALID', 'invalid or expired recovery code');
      await deps.store.revokeSessions(account.accountId, now());
      return { ok: true as const, value: { passwordChanged: true } };
    },
  };
}
