// T028 prepared-route token tests. Proves tenant/tool/message/config/expiry
// binding, allowed finalization via explicit system-prompt rule, and that
// tokens carry no raw content or task IDs.

import { describe, expect, it } from 'vitest';
import {
  createPreparedToken,
  isAllowedFinalization,
  requestDigestFor,
  tokenContainsRaw,
  toolDigestFor,
  verifyPreparedToken,
  verifyTokenSignature,
} from '../src/modules/routing/application/token.js';

const SECRET = 'test-signing-secret-32-bytes-long!!';
const TENANT = 'ten_tokentest001' as const;
const OTHER_TENANT = 'ten_other000001' as const;
const POLICY = 'pol_tokentest001' as const;
const CATALOG = 'rev_tokentest001' as const;
const CANDIDATE = 'cand_tokentest001' as const;
const DECISION = 'dec_tokentest001' as const;

function baseDigests() {
  const rd = requestDigestFor([{ role: 'user', content: [{ type: 'text', text: 'fix the bug' }] }]);
  const td = toolDigestFor(['search', 'edit']);
  return { rd, td };
}

function tokenAt(
  now: number,
  overrides: Partial<Parameters<typeof createPreparedToken>[0]> = {},
): string {
  const { rd, td } = baseDigests();
  return createPreparedToken({
    tenantId: TENANT,
    decisionId: DECISION,
    candidateId: CANDIDATE,
    policyVersion: POLICY,
    catalogRevision: CATALOG,
    requestDigest: rd,
    toolDigest: td,
    nowMs: now,
    ttlMs: 5 * 60 * 1000,
    secret: SECRET,
    ...overrides,
  });
}

describe('prepared-route token', () => {
  it('creates a token bound to tenant/request/tools/config/expiry', () => {
    const now = 1000;
    const token = tokenAt(now);
    const { rd, td } = baseDigests();
    const verified = verifyPreparedToken({
      token,
      secret: SECRET,
      nowMs: now + 1000,
      expectedTenantId: TENANT,
      liveRequestDigest: rd,
      liveToolDigest: td,
      livePolicyVersion: POLICY,
      liveCatalogRevision: CATALOG,
      liveCandidateId: CANDIDATE,
    });
    expect(verified.ok).toBe(true);
  });

  it('rejects changed tenant, tool schema, message, config, and expiry', () => {
    const now = 1000;
    const token = tokenAt(now);
    const { rd, td } = baseDigests();
    const changedRd = requestDigestFor([
      { role: 'user', content: [{ type: 'text', text: 'different' }] },
    ]);
    const changedTd = toolDigestFor(['search', 'other']);
    expect(
      verifyTokenSignature({
        token,
        secret: SECRET,
        nowMs: now + 1000,
        expectedTenantId: OTHER_TENANT,
      }).ok,
    ).toBe(false);
    expect(
      verifyPreparedToken({
        token,
        secret: SECRET,
        nowMs: now + 1000,
        expectedTenantId: TENANT,
        liveRequestDigest: changedRd,
        liveToolDigest: td,
        livePolicyVersion: POLICY,
        liveCatalogRevision: CATALOG,
        liveCandidateId: CANDIDATE,
      }).ok,
    ).toBe(false);
    expect(
      verifyPreparedToken({
        token,
        secret: SECRET,
        nowMs: now + 1000,
        expectedTenantId: TENANT,
        liveRequestDigest: rd,
        liveToolDigest: changedTd,
        livePolicyVersion: POLICY,
        liveCatalogRevision: CATALOG,
        liveCandidateId: CANDIDATE,
      }).ok,
    ).toBe(false);
    expect(
      verifyPreparedToken({
        token,
        secret: SECRET,
        nowMs: now + 1000,
        expectedTenantId: TENANT,
        liveRequestDigest: rd,
        liveToolDigest: td,
        livePolicyVersion: 'pol_other00001' as const,
        liveCatalogRevision: CATALOG,
        liveCandidateId: CANDIDATE,
      }).ok,
    ).toBe(false);
    expect(
      verifyPreparedToken({
        token,
        secret: SECRET,
        nowMs: now + 1000,
        expectedTenantId: TENANT,
        liveRequestDigest: rd,
        liveToolDigest: td,
        livePolicyVersion: POLICY,
        liveCatalogRevision: 'rev_other00001' as const,
        liveCandidateId: CANDIDATE,
      }).ok,
    ).toBe(false);
    expect(
      verifyPreparedToken({
        token,
        secret: SECRET,
        nowMs: now + 1000,
        expectedTenantId: TENANT,
        liveRequestDigest: rd,
        liveToolDigest: td,
        livePolicyVersion: POLICY,
        liveCatalogRevision: CATALOG,
        liveCandidateId: 'cand_other00001' as const,
      }).ok,
    ).toBe(false);
    // Expired
    expect(
      verifyTokenSignature({
        token,
        secret: SECRET,
        nowMs: now + 10 * 60 * 1000,
        expectedTenantId: TENANT,
      }).ok,
    ).toBe(false);
    // Wrong secret
    expect(
      verifyTokenSignature({
        token,
        secret: 'wrong-secret',
        nowMs: now + 1000,
        expectedTenantId: TENANT,
      }).ok,
    ).toBe(false);
  });

  it('allows finalized prompt transformation only through explicit system-prefix rule', () => {
    const prep = [{ role: 'user', content: [{ type: 'text', text: 'hello' }] }];
    const withSystem = [
      {
        role: 'system',
        content: [
          { type: 'text', text: 'You are a coding agent. Provider mock model mock-tool-model.' },
        ],
      },
      { role: 'user', content: [{ type: 'text', text: 'hello' }] },
    ];
    const mutatedUser = [{ role: 'user', content: [{ type: 'text', text: 'goodbye' }] }];
    expect(isAllowedFinalization({ preparedMessages: prep, liveMessages: withSystem })).toBe(true);
    expect(isAllowedFinalization({ preparedMessages: prep, liveMessages: mutatedUser })).toBe(
      false,
    );
    expect(isAllowedFinalization({ preparedMessages: prep, liveMessages: prep })).toBe(true);
    // System superset allowed, but user change not
    const prepWithSystem = [
      { role: 'system', content: [{ type: 'text', text: 'base' }] },
      { role: 'user', content: [{ type: 'text', text: 'hello' }] },
    ];
    const liveWithExtendedSystem = [
      { role: 'system', content: [{ type: 'text', text: 'base + provider mock' }] },
      { role: 'user', content: [{ type: 'text', text: 'hello' }] },
    ];
    expect(
      isAllowedFinalization({
        preparedMessages: prepWithSystem,
        liveMessages: liveWithExtendedSystem,
      }),
    ).toBe(true);
  });

  it('contains no raw messages, credentials, or task IDs', () => {
    const now = 1000;
    const token = tokenAt(now);
    expect(tokenContainsRaw(token, 'fix the bug')).toBe(false);
    expect(tokenContainsRaw(token, SECRET)).toBe(false);
    const payload = JSON.parse(
      Buffer.from(token.split('.')[0] as string, 'base64url').toString('utf8'),
    ) as Record<string, unknown>;
    expect(payload).not.toHaveProperty('messages');
    expect(payload).not.toHaveProperty('taskId');
    expect(payload).not.toHaveProperty('task_id');
    expect(payload).not.toHaveProperty('credentials');
    expect(payload).not.toHaveProperty('apiKey');
    // Only digests, not raw
    expect(payload).toHaveProperty('rd');
    expect(payload).toHaveProperty('td');
    expect(typeof payload['rd']).toBe('string');
  });

  it('rejects replay with tampered payload', () => {
    const now = 1000;
    const token = tokenAt(now);
    const [payloadB64, sig] = token.split('.') as [string, string];
    const payload = JSON.parse(Buffer.from(payloadB64, 'base64url').toString('utf8')) as Record<
      string,
      unknown
    >;
    payload['cid'] = 'cand_tampered001';
    const tamperedPayloadB64 = Buffer.from(JSON.stringify(payload), 'utf8').toString('base64url');
    const tampered = `${tamperedPayloadB64}.${sig}`;
    expect(
      verifyTokenSignature({
        token: tampered,
        secret: SECRET,
        nowMs: now + 1000,
        expectedTenantId: TENANT,
      }).ok,
    ).toBe(false);
  });
});
