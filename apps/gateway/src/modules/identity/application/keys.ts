// Customer API-key lifecycle service (FE018). Keys are tenant- and (optionally)
// application-scoped. Secrets are returned once and never listed, logged or
// re-read; all storage is digest-only behind the key gateway port.
import { can } from '../domain/permissions.js';
import { identityFail, type IdentityResult } from './service.js';
import type { MembershipRef } from '../adapters/workspaces-postgres.js';
import type { ApplicationRecord } from '../adapters/applications-postgres.js';

export interface ScopedKeyRecord {
  readonly publicId: string;
  readonly prefix: string;
  readonly name: string;
  readonly tenantId: string;
  readonly applicationId: string | null;
  readonly createdAt: Date;
  readonly expiresAt: Date | null;
  readonly lastUsedAt: Date | null;
  readonly status: 'active' | 'revoked' | 'expired';
  readonly createdByAccountId: string | null;
}

export interface IssuedScopedKey {
  readonly key: string;
  readonly publicId: string | null;
  readonly prefix: string;
  readonly expiresAt: Date | null;
  readonly applicationId: string | null;
}

/** Structural port satisfied by the access module's key store. */
export interface KeyGateway {
  issueScopedKey(input: {
    tenantId: string;
    name: string;
    applicationId: string | null;
    createdByAccountId: string | null;
    expiresAtMs: number | null;
    isAdmin?: boolean;
  }): Promise<{ ok: true; value: IssuedScopedKey } | { ok: false; error: unknown }>;
  listKeys(
    tenantId: string,
    applicationId: string | null,
    nowMs: number,
  ): Promise<ScopedKeyRecord[]>;
  revokeKeyByPublicId(tenantId: string, publicId: string): Promise<boolean>;
}

export interface KeyServiceDeps {
  readonly keys: KeyGateway;
  readonly getMembership: (workspaceId: string, accountId: string) => Promise<MembershipRef | null>;
  readonly getApplication: (
    workspaceId: string,
    applicationId: string,
  ) => Promise<ApplicationRecord | null>;
  readonly now?: () => number;
  readonly maxExpiryMs?: number;
}

export interface KeyService {
  create(input: {
    actorAccountId: string;
    workspaceId: string;
    applicationId: string;
    name: string;
    expiresAtMs?: number | null;
  }): Promise<IdentityResult<{ key: string; prefix: string; record: ScopedKeyRecord }>>;
  list(
    actorAccountId: string,
    workspaceId: string,
    applicationId: string,
  ): Promise<IdentityResult<ScopedKeyRecord[]>>;
  revoke(input: {
    actorAccountId: string;
    workspaceId: string;
    applicationId: string;
    keyId: string;
  }): Promise<IdentityResult<{ revoked: boolean }>>;
  rotate(input: {
    actorAccountId: string;
    workspaceId: string;
    applicationId: string;
    keyId: string;
    revokeOld?: boolean;
  }): Promise<
    IdentityResult<{ key: string; prefix: string; record: ScopedKeyRecord; revokedOld: boolean }>
  >;
}

const ONE_YEAR_MS = 365 * 24 * 60 * 60 * 1000;

export function createKeyService(deps: KeyServiceDeps): KeyService {
  const now = deps.now ?? Date.now;
  const maxExpiry = deps.maxExpiryMs ?? ONE_YEAR_MS;

  async function membership(
    actorAccountId: string,
    workspaceId: string,
  ): Promise<IdentityResult<MembershipRef>> {
    const found = await deps.getMembership(workspaceId, actorAccountId);
    if (!found || found.status !== 'active')
      return identityFail('FORBIDDEN', 'not a member of this workspace');
    return { ok: true, value: found };
  }

  async function scopedApplication(
    actorAccountId: string,
    workspaceId: string,
    applicationId: string,
  ): Promise<IdentityResult<{ role: MembershipRef['role']; application: ApplicationRecord }>> {
    const member = await membership(actorAccountId, workspaceId);
    if (!member.ok) return member;
    const application = await deps.getApplication(workspaceId, applicationId);
    if (!application) return identityFail('NOT_FOUND', 'application not found in this workspace');
    return { ok: true, value: { role: member.value.role, application } };
  }

  return {
    async create({ actorAccountId, workspaceId, applicationId, name, expiresAtMs = null }) {
      const scoped = await scopedApplication(actorAccountId, workspaceId, applicationId);
      if (!scoped.ok) return scoped;
      if (!can(scoped.value.role, 'key:write')) {
        return identityFail('FORBIDDEN', 'role cannot create keys');
      }
      if (name.trim().length === 0 || name.length > 128) {
        return identityFail('INVALID_REQUEST', 'key name must be 1-128 characters');
      }
      const at = now();
      if (expiresAtMs !== null && (expiresAtMs <= at || expiresAtMs - at > maxExpiry)) {
        return identityFail('INVALID_REQUEST', 'expiry must be in the future and within one year');
      }
      const issued = await deps.keys.issueScopedKey({
        tenantId: workspaceId,
        name: name.trim(),
        applicationId,
        createdByAccountId: actorAccountId,
        expiresAtMs,
      });
      if (!issued.ok) return identityFail('INVALID_REQUEST', 'key issuance failed');
      const records = await deps.keys.listKeys(workspaceId, applicationId, at);
      const record = records.find((r) => r.publicId === issued.value.publicId);
      if (!record) return identityFail('NOT_FOUND', 'issued key metadata not found');
      return { ok: true, value: { key: issued.value.key, prefix: issued.value.prefix, record } };
    },

    async list(actorAccountId, workspaceId, applicationId) {
      const scoped = await scopedApplication(actorAccountId, workspaceId, applicationId);
      if (!scoped.ok) return scoped;
      if (!can(scoped.value.role, 'key:read')) {
        return identityFail('FORBIDDEN', 'role cannot read keys');
      }
      return { ok: true, value: await deps.keys.listKeys(workspaceId, applicationId, now()) };
    },

    async revoke({ actorAccountId, workspaceId, applicationId, keyId }) {
      const scoped = await scopedApplication(actorAccountId, workspaceId, applicationId);
      if (!scoped.ok) return scoped;
      if (!can(scoped.value.role, 'key:write')) {
        return identityFail('FORBIDDEN', 'role cannot revoke keys');
      }
      // Tenant scope makes cross-tenant revocation impossible; the public id is
      // the only identifier accepted (never the secret or its hash).
      const existing = await deps.keys.listKeys(workspaceId, applicationId, now());
      if (!existing.some((key) => key.publicId === keyId)) {
        return identityFail('NOT_FOUND', 'key not found in this application');
      }
      const revoked = await deps.keys.revokeKeyByPublicId(workspaceId, keyId);
      return { ok: true, value: { revoked } };
    },

    async rotate({ actorAccountId, workspaceId, applicationId, keyId, revokeOld = false }) {
      const scoped = await scopedApplication(actorAccountId, workspaceId, applicationId);
      if (!scoped.ok) return scoped;
      if (!can(scoped.value.role, 'key:write')) {
        return identityFail('FORBIDDEN', 'role cannot rotate keys');
      }
      const existing = await deps.keys.listKeys(workspaceId, applicationId, now());
      const old = existing.find((key) => key.publicId === keyId);
      if (!old) return identityFail('NOT_FOUND', 'key not found in this application');
      if (old.status === 'revoked') return identityFail('CONFLICT', 'key is already revoked');
      const issued = await deps.keys.issueScopedKey({
        tenantId: workspaceId,
        name: old.name,
        applicationId,
        createdByAccountId: actorAccountId,
        expiresAtMs: old.expiresAt === null ? null : old.expiresAt.getTime(),
      });
      if (!issued.ok) return identityFail('INVALID_REQUEST', 'key issuance failed');
      let revokedOld = false;
      if (revokeOld) revokedOld = await deps.keys.revokeKeyByPublicId(workspaceId, keyId);
      const records = await deps.keys.listKeys(workspaceId, applicationId, now());
      const record = records.find((r) => r.publicId === issued.value.publicId);
      if (!record) return identityFail('NOT_FOUND', 'rotated key metadata not found');
      return {
        ok: true,
        value: { key: issued.value.key, prefix: issued.value.prefix, record, revokedOld },
      };
    },
  };
}
