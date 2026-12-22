// OIDC adapter port plus a deterministic local test issuer (FE015).
//
// The port is standards-based (authorization code + PKCE S256, state and nonce).
// The local test issuer is development/test-only and is rejected by production
// configuration. The real adapter performs discovery, token exchange and full
// ID-token verification (iss/aud/exp/nonce + RS256 JWKS signature); it never
// trusts an unverified token.
import { createHash, createPublicKey, createVerify, randomUUID } from 'node:crypto';
import { constantTimeEqual, type VerifiedIdentity } from '../domain/identity.js';

export interface AuthorizeParams {
  readonly state: string;
  readonly nonce: string;
  readonly codeChallenge: string;
  readonly redirectUri: string;
}

export interface ExchangeParams {
  readonly code: string;
  readonly codeVerifier: string;
  readonly nonce: string;
  readonly redirectUri: string;
  readonly nowMs: number;
}

export type OidcOutcome =
  | { readonly ok: true; readonly identity: VerifiedIdentity }
  | { readonly ok: false; readonly code: string; readonly message: string };

export interface OidcPort {
  readonly provider: string;
  readonly kind: 'oidc' | 'local-test';
  authorizeUrl(params: AuthorizeParams): Promise<string>;
  exchangeAndVerify(params: ExchangeParams): Promise<OidcOutcome>;
}

function base64UrlJson(segment: string): Record<string, unknown> {
  return JSON.parse(Buffer.from(segment, 'base64url').toString('utf8')) as Record<string, unknown>;
}

export interface VerifyIdTokenOptions {
  readonly issuer: string;
  readonly audience: string;
  readonly nonce: string;
  readonly jwks: readonly Record<string, unknown>[];
  readonly nowMs: number;
  readonly clockSkewSeconds?: number;
}

export type IdTokenResult =
  | { readonly ok: true; readonly claims: Record<string, unknown> }
  | { readonly ok: false; readonly message: string };

/**
 * Verify an RS256 ID token: structure, signature against the discovered JWKS,
 * issuer, audience, expiry and nonce. Any failure rejects the login.
 */
export function verifyIdToken(idToken: string, options: VerifyIdTokenOptions): IdTokenResult {
  const parts = idToken.split('.');
  if (parts.length !== 3) return { ok: false, message: 'id_token is not a compact JWS' };
  const [headerPart, payloadPart, signaturePart] = parts as [string, string, string];
  let header: Record<string, unknown>;
  let claims: Record<string, unknown>;
  try {
    header = base64UrlJson(headerPart);
    claims = base64UrlJson(payloadPart);
  } catch {
    return { ok: false, message: 'id_token is not decodable' };
  }
  if (header['alg'] !== 'RS256')
    return { ok: false, message: `unsupported alg ${String(header['alg'])}` };
  const kid = typeof header['kid'] === 'string' ? header['kid'] : undefined;
  const jwk = options.jwks.find((key) => (kid === undefined ? true : key['kid'] === kid));
  if (jwk === undefined) return { ok: false, message: 'no matching signing key' };
  try {
    const verifier = createVerify('RSA-SHA256');
    verifier.update(`${headerPart}.${payloadPart}`);
    verifier.end();
    const publicKey = createPublicKey({ key: jwk as never, format: 'jwk' });
    if (!verifier.verify(publicKey, Buffer.from(signaturePart, 'base64url'))) {
      return { ok: false, message: 'signature does not verify' };
    }
  } catch (error) {
    return { ok: false, message: `signature check failed: ${(error as Error).message}` };
  }
  const skew = (options.clockSkewSeconds ?? 60) * 1000;
  if (claims['iss'] !== options.issuer) return { ok: false, message: 'issuer mismatch' };
  const aud = claims['aud'];
  const audiences = Array.isArray(aud) ? aud : [aud];
  if (!audiences.includes(options.audience)) return { ok: false, message: 'audience mismatch' };
  const claimsNonce = claims['nonce'];
  if (typeof claimsNonce !== 'string' || !constantTimeEqual(claimsNonce, options.nonce)) {
    return { ok: false, message: 'nonce mismatch' };
  }
  const exp = claims['exp'];
  if (typeof exp !== 'number' || exp * 1000 + skew < options.nowMs) {
    return { ok: false, message: 'id_token expired' };
  }
  return { ok: true, claims };
}

interface LocalGrant {
  readonly identity: VerifiedIdentity;
  readonly nonce: string;
  readonly codeChallenge: string;
  readonly redirectUri: string;
  consumed: boolean;
}

/**
 * Deterministic in-memory issuer for development and tests. It accepts a PKCE
 * challenge at grant time and validates it at exchange time, exactly like a real
 * issuer. It must never be selected in production (see `assertNonProduction`).
 */
export function createLocalTestIssuer(seed: VerifiedIdentity[] = []): OidcPort & {
  grantCode(params: {
    subject: string;
    nonce: string;
    codeChallenge: string;
    redirectUri: string;
  }): string;
  deny(): { error: string; errorDescription: string };
} {
  const bySubject = new Map(seed.map((identity) => [identity.subject, identity]));
  const grants = new Map<string, LocalGrant>();
  return {
    provider: 'local-test',
    kind: 'local-test',
    async authorizeUrl(params) {
      return `http://local-issuer.test/authorize?state=${encodeURIComponent(params.state)}&nonce=${encodeURIComponent(params.nonce)}&code_challenge=${encodeURIComponent(params.codeChallenge)}&redirect_uri=${encodeURIComponent(params.redirectUri)}`;
    },
    grantCode({ subject, nonce, codeChallenge, redirectUri }) {
      const identity = bySubject.get(subject);
      if (!identity) throw new Error(`unknown local-test subject ${subject}`);
      const code = `code_${randomUUID().replace(/-/g, '')}`;
      grants.set(code, { identity, nonce, codeChallenge, redirectUri, consumed: false });
      return code;
    },
    deny() {
      return { error: 'access_denied', errorDescription: 'user denied consent' };
    },
    async exchangeAndVerify(params) {
      const grant = grants.get(params.code);
      if (!grant) return { ok: false, code: 'invalid_grant', message: 'unknown code' };
      if (grant.consumed) return { ok: false, code: 'invalid_grant', message: 'code already used' };
      grant.consumed = true;
      if (grant.redirectUri !== params.redirectUri) {
        return { ok: false, code: 'invalid_grant', message: 'redirect_uri mismatch' };
      }
      // PKCE: sha256(verifier) must equal the recorded challenge.
      const challenge = createHash('sha256')
        .update(params.codeVerifier, 'ascii')
        .digest('base64url');
      if (challenge !== grant.codeChallenge) {
        return { ok: false, code: 'invalid_grant', message: 'PKCE verification failed' };
      }
      if (grant.nonce !== params.nonce) {
        return { ok: false, code: 'invalid_grant', message: 'nonce mismatch' };
      }
      return { ok: true, identity: grant.identity };
    },
  };
}

export interface OidcAdapterConfig {
  readonly issuer: string;
  readonly clientId: string;
  readonly clientSecret?: string;
  readonly redirectUri: string;
  readonly scope?: string;
}

/** The real adapter. Network calls are exercised only in the live sandbox (FE075). */
export function createOidcAdapter(
  config: OidcAdapterConfig,
  fetchImpl: typeof globalThis.fetch,
): OidcPort {
  interface Discovery {
    authorization_endpoint: string;
    token_endpoint: string;
    jwks_uri: string;
  }
  let discovery: Promise<Discovery> | undefined;
  const discover = (): Promise<Discovery> => {
    discovery ??= fetchImpl(
      `${config.issuer.replace(/\/$/, '')}/.well-known/openid-configuration`,
    ).then(async (response) => {
      if (!response.ok) throw new Error(`discovery failed: HTTP ${response.status}`);
      return (await response.json()) as Discovery;
    });
    return discovery;
  };
  return {
    provider: 'oidc',
    kind: 'oidc',
    authorizeUrl(params) {
      return discover().then((metadata) => {
        const endpoint = new URL(metadata.authorization_endpoint);
        const issuer = new URL(config.issuer);
        if (
          endpoint.protocol !== 'https:' &&
          !(issuer.protocol === 'http:' && endpoint.protocol === 'http:')
        ) {
          throw new Error('OIDC authorization endpoint must use HTTPS');
        }
        const query = new URLSearchParams({
          response_type: 'code',
          client_id: config.clientId,
          redirect_uri: params.redirectUri,
          scope: config.scope ?? 'openid email profile',
          state: params.state,
          nonce: params.nonce,
          code_challenge: params.codeChallenge,
          code_challenge_method: 'S256',
        });
        endpoint.search = query.toString();
        return endpoint.toString();
      });
    },
    async exchangeAndVerify(params): Promise<OidcOutcome> {
      let discovered: Discovery;
      try {
        discovered = await discover();
      } catch (error) {
        return { ok: false, code: 'issuer_unavailable', message: (error as Error).message };
      }
      const body = new URLSearchParams({
        grant_type: 'authorization_code',
        code: params.code,
        redirect_uri: params.redirectUri,
        client_id: config.clientId,
        code_verifier: params.codeVerifier,
        ...(config.clientSecret ? { client_secret: config.clientSecret } : {}),
      });
      let tokens: { id_token?: string };
      try {
        const response = await fetchImpl(discovered.token_endpoint, {
          method: 'POST',
          headers: {
            'content-type': 'application/x-www-form-urlencoded',
            accept: 'application/json',
          },
          body: body.toString(),
        });
        if (!response.ok)
          return { ok: false, code: 'exchange_failed', message: `HTTP ${response.status}` };
        tokens = (await response.json()) as { id_token?: string };
      } catch (error) {
        return { ok: false, code: 'exchange_failed', message: (error as Error).message };
      }
      if (!tokens.id_token)
        return { ok: false, code: 'missing_id_token', message: 'no id_token returned' };
      let jwks: readonly Record<string, unknown>[];
      try {
        const response = await fetchImpl(discovered.jwks_uri);
        jwks = ((await response.json()) as { keys: Record<string, unknown>[] }).keys ?? [];
      } catch (error) {
        return { ok: false, code: 'jwks_unavailable', message: (error as Error).message };
      }
      const verified = verifyIdToken(tokens.id_token, {
        issuer: config.issuer,
        audience: config.clientId,
        nonce: params.nonce,
        jwks,
        nowMs: params.nowMs,
      });
      if (!verified.ok) return { ok: false, code: 'invalid_id_token', message: verified.message };
      const claims = verified.claims;
      const email = typeof claims['email'] === 'string' ? claims['email'] : undefined;
      if (!email)
        return { ok: false, code: 'missing_email', message: 'id_token has no email claim' };
      return {
        ok: true,
        identity: {
          provider: config.issuer,
          subject: String(claims['sub']),
          email,
          emailVerified: claims['email_verified'] === true,
          fullName: typeof claims['name'] === 'string' ? claims['name'] : email,
          ...(typeof claims['preferred_username'] === 'string'
            ? { displayName: claims['preferred_username'] }
            : {}),
        },
      };
    },
  };
}

/** Production must never select the local test issuer. */
export function assertNonProduction(port: OidcPort, environment: string): void {
  if (port.kind === 'local-test' && environment === 'production') {
    throw new Error('local-test identity issuer is not allowed in production');
  }
}
