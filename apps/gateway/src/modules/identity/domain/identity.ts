// Identity domain: tokens, cookies, PKCE, return-URL safety and role mapping
// (FE015). Pure functions only — no storage, no network.
import { createHash, randomBytes, timingSafeEqual } from 'node:crypto';

export const SESSION_COOKIE = 'heimdall_session';
export const SESSION_TTL_MS = 12 * 60 * 60 * 1000;
export const LOGIN_STATE_TTL_MS = 10 * 60 * 1000;

export type MembershipRole = 'owner' | 'admin' | 'developer' | 'viewer';
export type PrincipalKind = 'human' | 'machine' | 'platform-operator' | 'platform-support';

export interface VerifiedIdentity {
  readonly provider: string;
  readonly subject: string;
  readonly email: string;
  readonly emailVerified: boolean;
  readonly fullName: string;
  readonly displayName?: string;
}

/** 256-bit URL-safe session token. */
export function generateSessionToken(): string {
  return randomBytes(32).toString('base64url');
}

/** Only the digest is stored; a database read can never reveal a live token. */
export function hashToken(token: string): string {
  return createHash('sha256').update(token, 'utf8').digest('hex');
}

export function constantTimeEqual(a: string, b: string): boolean {
  const left = Buffer.from(a, 'utf8');
  const right = Buffer.from(b, 'utf8');
  return left.length === right.length && timingSafeEqual(left, right);
}

export interface CookieOptions {
  readonly secure: boolean;
  readonly maxAgeSeconds?: number;
}

/**
 * Session cookie: HttpOnly, SameSite=Lax, Secure in production, path-scoped.
 * The session token is never exposed to JavaScript.
 */
export function serializeSessionCookie(token: string, options: CookieOptions): string {
  const parts = [
    `${SESSION_COOKIE}=${token}`,
    'Path=/',
    'HttpOnly',
    'SameSite=Lax',
    `Max-Age=${options.maxAgeSeconds ?? Math.floor(SESSION_TTL_MS / 1000)}`,
  ];
  if (options.secure) parts.push('Secure');
  return parts.join('; ');
}

export function clearSessionCookie(options: CookieOptions): string {
  const parts = [`${SESSION_COOKIE}=`, 'Path=/', 'HttpOnly', 'SameSite=Lax', 'Max-Age=0'];
  if (options.secure) parts.push('Secure');
  return parts.join('; ');
}

/**
 * A return destination must be a same-site path. Protocol-relative (`//host`)
 * and absolute foreign origins are rejected, so a callback cannot become an
 * open redirect.
 */
export function isAllowedReturnTo(
  returnTo: string,
  allowedOrigins: readonly string[] = [],
): boolean {
  if (returnTo.length === 0 || returnTo.length > 2048) return false;
  if (returnTo.startsWith('/')) return !returnTo.startsWith('//');
  try {
    const url = new URL(returnTo);
    return allowedOrigins.includes(url.origin);
  } catch {
    return false;
  }
}

export function sanitizeReturnTo(
  returnTo: unknown,
  allowedOrigins: readonly string[] = [],
): string {
  return typeof returnTo === 'string' && isAllowedReturnTo(returnTo, allowedOrigins)
    ? returnTo
    : '/console';
}

export interface PkcePair {
  readonly verifier: string;
  readonly challenge: string;
}

/** PKCE S256 (RFC 7636). */
export function createPkcePair(): PkcePair {
  const verifier = randomBytes(32).toString('base64url');
  const challenge = createHash('sha256').update(verifier, 'ascii').digest('base64url');
  return { verifier, challenge };
}

export function createState(): string {
  return randomBytes(16).toString('base64url');
}

export function createNonce(): string {
  return randomBytes(16).toString('base64url');
}
