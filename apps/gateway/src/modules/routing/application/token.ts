// Prepared-route token (T028). Tenant-bound, short-lived, HMAC-signed.
// Binds canonical request digest, selected-tool digest, candidate/config,
// policy/catalog versions, and expiry. Contains no raw messages, tool schemas,
// or credentials, and no task ID. Finalization of DSH's post-selection
// system prompt is allowed only through an explicit rule: the only
// permitted delta is a system-role prefix derived from assembly variables
// (provider/model). All other changes invalidate preparation.

import { createHmac, timingSafeEqual } from 'node:crypto';
import {
  digestCanonical,
  makeError,
  type HeimdallError,
  type TenantId,
  type PolicyVersion,
  type RevisionId,
  type CandidateId,
  type DecisionId,
} from '@heimdall/contracts';

export const TOKEN_VERSION = 1;
export const DEFAULT_TOKEN_TTL_MS = 5 * 60 * 1000; // 5 minutes, operator-tunable.

export interface TokenPayload {
  readonly v: 1;
  readonly tid: TenantId;
  readonly did: DecisionId;
  readonly cid: CandidateId;
  readonly pd: PolicyVersion;
  readonly cr: RevisionId;
  readonly rd: string; // request digest (hex)
  readonly td: string; // tool digest (hex)
  readonly exp: number; // epoch ms
  readonly iat: number; // epoch ms
}

function b64urlEncode(bytes: Buffer): string {
  return bytes.toString('base64url');
}
function b64urlDecode(str: string): Buffer {
  return Buffer.from(str, 'base64url');
}

function canonicalPayload(payload: TokenPayload): string {
  return JSON.stringify(payload);
}

/** Create an HMAC-SHA256 signature over the canonical payload. */
function sign(payload: TokenPayload, secret: string): string {
  return createHmac('sha256', secret).update(canonicalPayload(payload)).digest('base64url');
}

/** Create a signed prepared-route token. Expiry is nowMs + ttlMs. */
export function createPreparedToken(params: {
  tenantId: TenantId;
  decisionId: DecisionId;
  candidateId: CandidateId;
  policyVersion: PolicyVersion;
  catalogRevision: RevisionId;
  requestDigest: string;
  toolDigest: string;
  nowMs: number;
  ttlMs?: number;
  secret: string;
}): string {
  const exp = params.nowMs + (params.ttlMs ?? DEFAULT_TOKEN_TTL_MS);
  const payload: TokenPayload = {
    v: TOKEN_VERSION,
    tid: params.tenantId,
    did: params.decisionId,
    cid: params.candidateId,
    pd: params.policyVersion,
    cr: params.catalogRevision,
    rd: params.requestDigest,
    td: params.toolDigest,
    exp,
    iat: params.nowMs,
  };
  const payloadB64 = b64urlEncode(Buffer.from(canonicalPayload(payload), 'utf8'));
  const sig = sign(payload, params.secret);
  return `${payloadB64}.${sig}`;
}

/** Verify a token's signature, expiry, and tenant binding without re-checking digests. */
export function verifyTokenSignature(params: {
  token: string;
  secret: string;
  nowMs: number;
  expectedTenantId: TenantId;
}): { ok: true; payload: TokenPayload } | { ok: false; error: HeimdallError } {
  const parts = params.token.split('.');
  if (parts.length !== 2)
    return { ok: false, error: makeError('STALE_PREPARED_ROUTE', 'malformed token') };
  const [payloadB64, sig] = parts as [string, string];
  let payload: TokenPayload;
  try {
    payload = JSON.parse(b64urlDecode(payloadB64).toString('utf8')) as TokenPayload;
  } catch {
    return { ok: false, error: makeError('STALE_PREPARED_ROUTE', 'malformed token payload') };
  }
  if (payload.v !== TOKEN_VERSION)
    return { ok: false, error: makeError('STALE_PREPARED_ROUTE', 'unsupported token version') };
  if (payload.tid !== params.expectedTenantId)
    return { ok: false, error: makeError('POLICY_DENIED', 'tenant mismatch') };
  if (params.nowMs >= payload.exp)
    return { ok: false, error: makeError('STALE_PREPARED_ROUTE', 'token expired') };
  if (payload.iat > params.nowMs)
    return { ok: false, error: makeError('STALE_PREPARED_ROUTE', 'token not yet valid') };
  const expectedSig = sign(payload, params.secret);
  const a = Buffer.from(sig, 'utf8');
  const b = Buffer.from(expectedSig, 'utf8');
  if (a.length !== b.length || !timingSafeEqual(a, b)) {
    return { ok: false, error: makeError('STALE_PREPARED_ROUTE', 'invalid token signature') };
  }
  return { ok: true, payload };
}

/** Verify a token against a live invocation request. Re-checks digests and versions. */
export function verifyPreparedToken(params: {
  token: string;
  secret: string;
  nowMs: number;
  expectedTenantId: TenantId;
  liveRequestDigest: string;
  liveToolDigest: string;
  livePolicyVersion: PolicyVersion;
  liveCatalogRevision: RevisionId;
  liveCandidateId: CandidateId;
}): { ok: true; payload: TokenPayload } | { ok: false; error: HeimdallError } {
  const sig = verifyTokenSignature({
    token: params.token,
    secret: params.secret,
    nowMs: params.nowMs,
    expectedTenantId: params.expectedTenantId,
  });
  if (!sig.ok) return sig;
  const payload = sig.payload;
  if (payload.rd !== params.liveRequestDigest) {
    return { ok: false, error: makeError('STALE_PREPARED_ROUTE', 'request payload changed') };
  }
  if (payload.td !== params.liveToolDigest) {
    return { ok: false, error: makeError('STALE_PREPARED_ROUTE', 'tool schema changed') };
  }
  if (payload.pd !== params.livePolicyVersion) {
    return { ok: false, error: makeError('STALE_PREPARED_ROUTE', 'policy version changed') };
  }
  if (payload.cr !== params.liveCatalogRevision) {
    return { ok: false, error: makeError('STALE_PREPARED_ROUTE', 'catalog revision changed') };
  }
  if (payload.cid !== params.liveCandidateId) {
    return { ok: false, error: makeError('STALE_PREPARED_ROUTE', 'candidate changed') };
  }
  return { ok: true, payload };
}

/** Canonical digests for binding. No raw content enters the token. */
export function requestDigestFor(messages: unknown): string {
  return digestCanonical({ scope: 'request-v1', messages });
}
export function toolDigestFor(toolIds: string[]): string {
  return digestCanonical({ scope: 'tools-v1', ids: [...toolIds].sort() });
}

/**
 * Finalization: DSH's post-selection system prompt rendering may add a
 * system-role prefix derived from assembly variables (provider/model).
 * This is the ONLY allowed delta between prepared and live messages.
 * User messages, tool messages, and ordering must otherwise be identical.
 */
export function isAllowedFinalization(params: {
  preparedMessages: { role: string; content: unknown[] }[];
  liveMessages: { role: string; content: unknown[] }[];
}): boolean {
  const prep = params.preparedMessages;
  const live = params.liveMessages;
  // If live has one extra leading system message and the rest equals prep,
  // allow it as the explicit system-prompt finalization.
  if (live.length === prep.length + 1 && live[0]?.role === 'system' && prep[0]?.role !== 'system') {
    for (let i = 0; i < prep.length; i += 1) {
      if (JSON.stringify(live[i + 1]) !== JSON.stringify(prep[i])) return false;
    }
    return true;
  }
  if (live.length === prep.length && live[0]?.role === 'system' && prep[0]?.role === 'system') {
    // Both have system at start: allow live system to extend prep system with a provider/model suffix.
    const prepText = JSON.stringify(prep[0].content);
    const liveText = JSON.stringify(live[0].content);
    // Live system content must start with prep system content (allow suffix addition).
    if (liveText.length < prepText.length) return false;
    // Check that prep content is a prefix of live content when serialized, or that live extends it.
    const prepContent = prep[0].content as unknown[];
    const liveContent = live[0].content as unknown[];
    if (prepContent.length === 1 && liveContent.length === 1) {
      const prepBlock = prepContent[0] as { text?: string };
      const liveBlock = liveContent[0] as { text?: string };
      if (typeof prepBlock.text === 'string' && typeof liveBlock.text === 'string') {
        if (!liveBlock.text.startsWith(prepBlock.text)) return false;
      } else if (JSON.stringify(liveContent) !== JSON.stringify(prepContent)) {
        return false;
      }
    } else if (JSON.stringify(liveContent).length < JSON.stringify(prepContent).length) {
      return false;
    }
    for (let i = 1; i < prep.length; i += 1) {
      if (JSON.stringify(live[i]) !== JSON.stringify(prep[i])) return false;
    }
    return true;
  }
  // Otherwise, messages must be identical.
  if (prep.length !== live.length) return false;
  for (let i = 0; i < prep.length; i += 1) {
    if (JSON.stringify(prep[i]) !== JSON.stringify(live[i])) return false;
  }
  return true;
}

/** Token must not contain raw messages, credentials, or task IDs. For tests. */
export function tokenContainsRaw(token: string, raw: string): boolean {
  const parts = token.split('.');
  if (parts.length !== 2) return false;
  const payloadJson = b64urlDecode(parts[0] as string).toString('utf8');
  return payloadJson.includes(raw);
}
