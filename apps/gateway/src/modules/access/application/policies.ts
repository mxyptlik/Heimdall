// Policy management service (FE019): drafts are validated, publication is
// immutable, a stale concurrent save is refused, and a workspace rule may only
// narrow the platform baseline — never widen it.
import { type PolicyRule, type PolicyVersion, type TenantId } from '@heimdall/contracts';
import { resolvePolicy } from '../public.js';
import { can } from '../../identity/public.js';
import { PLATFORM_TENANT } from '../../routing/public.js';

export type PolicyErrorCode =
  | 'FORBIDDEN'
  | 'NOT_FOUND'
  | 'INVALID_REQUEST'
  | 'CONFLICT'
  | 'STALE_REVISION'
  | 'POLICY_WIDENING_DENIED';

export type PolicyResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: PolicyErrorCode; message: string; retryable: boolean };
    };

function fail<T>(code: PolicyErrorCode, message: string): PolicyResult<T> {
  return { ok: false, error: { code, message, retryable: code === 'CONFLICT' } };
}

export interface PolicyVersionRecord {
  readonly version: PolicyVersion;
  readonly rule: PolicyRule;
  readonly createdAt: Date;
  readonly active: boolean;
}

/** Structural port satisfied by the access store. */
export interface PolicyStore {
  getPolicy(tenantId: TenantId, version: PolicyVersion): Promise<PolicyRule | null>;
  latestPolicyVersion(tenantId: TenantId): Promise<PolicyVersion | null>;
  listPolicyVersions(
    tenantId: TenantId,
  ): Promise<{ version: PolicyVersion; rule: PolicyRule; createdAt: Date }[]>;
  insertPolicyVersion(
    tenantId: TenantId,
    version: PolicyVersion,
    rule: PolicyRule,
  ): Promise<{ ok: true } | { ok: false; error: { message: string } }>;
}

export interface PolicyServiceDeps {
  readonly store: PolicyStore;
  readonly getMembership: (
    workspaceId: string,
    accountId: string,
  ) => Promise<{ role: 'owner' | 'admin' | 'developer' | 'viewer'; status: string } | null>;
}

export interface PolicyDiffEntry {
  readonly path: string;
  readonly before: unknown;
  readonly after: unknown;
}

export interface PolicyService {
  list(actorAccountId: string, workspaceId: string): Promise<PolicyResult<PolicyVersionRecord[]>>;
  get(
    actorAccountId: string,
    workspaceId: string,
    version: string,
  ): Promise<PolicyResult<PolicyVersionRecord>>;
  publish(input: {
    actorAccountId: string;
    workspaceId: string;
    version: string;
    rule: PolicyRule;
    expectedActiveVersion?: string | null;
  }): Promise<PolicyResult<PolicyVersionRecord>>;
  diff(
    actorAccountId: string,
    workspaceId: string,
    from: string,
    to: string,
  ): Promise<PolicyResult<PolicyDiffEntry[]>>;
}

function shallowDiff(before: unknown, after: unknown, prefix = ''): PolicyDiffEntry[] {
  const entries: PolicyDiffEntry[] = [];
  const isObject = (v: unknown): v is Record<string, unknown> =>
    typeof v === 'object' && v !== null && !Array.isArray(v);
  if (isObject(before) && isObject(after)) {
    const keys = new Set([...Object.keys(before), ...Object.keys(after)]);
    for (const key of [...keys].sort()) {
      entries.push(...shallowDiff(before[key], after[key], prefix ? `${prefix}.${key}` : key));
    }
    return entries;
  }
  if (JSON.stringify(before) !== JSON.stringify(after)) {
    entries.push({ path: prefix || '(root)', before, after });
  }
  return entries;
}

export function createPolicyService(deps: PolicyServiceDeps): PolicyService {
  async function membership(actorAccountId: string, workspaceId: string) {
    const found = await deps.getMembership(workspaceId, actorAccountId);
    if (!found || found.status !== 'active')
      return fail<never>('FORBIDDEN', 'not a member of this workspace');
    return { ok: true as const, value: found };
  }

  return {
    async list(actorAccountId, workspaceId) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'policy:read'))
        return fail('FORBIDDEN', 'role cannot read policies');
      const latest = await deps.store.latestPolicyVersion(workspaceId as TenantId);
      const versions = await deps.store.listPolicyVersions(workspaceId as TenantId);
      return {
        ok: true,
        value: versions.map((v) => ({ ...v, active: v.version === latest })),
      };
    },

    async get(actorAccountId, workspaceId, version) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'policy:read'))
        return fail('FORBIDDEN', 'role cannot read policies');
      const rule = await deps.store.getPolicy(workspaceId as TenantId, version as PolicyVersion);
      if (!rule) return fail('NOT_FOUND', 'policy version not found');
      const latest = await deps.store.latestPolicyVersion(workspaceId as TenantId);
      return {
        ok: true,
        value: { version, rule, createdAt: new Date(), active: version === latest },
      };
    },

    async publish({ actorAccountId, workspaceId, version, rule, expectedActiveVersion }) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'policy:publish')) {
        return fail('FORBIDDEN', 'role cannot publish policies');
      }
      const platformVersion = await deps.store.latestPolicyVersion(PLATFORM_TENANT as TenantId);
      if (!platformVersion) return fail('INVALID_REQUEST', 'platform policy is not published');
      const platformRule = await deps.store.getPolicy(PLATFORM_TENANT as TenantId, platformVersion);
      if (!platformRule) return fail('INVALID_REQUEST', 'platform policy is not published');

      const currentActive = await deps.store.latestPolicyVersion(workspaceId as TenantId);
      if (expectedActiveVersion !== undefined && expectedActiveVersion !== currentActive) {
        return fail('STALE_REVISION', 'active policy changed since this draft was loaded');
      }

      const resolved = resolvePolicy({
        platform: platformRule,
        platformVersion,
        tenant: { version: version as PolicyVersion, override: rule },
        authenticatedTenant: workspaceId as TenantId,
      });
      if (!resolved.ok) {
        // resolvePolicy reports widening/invalid overrides; map to the specific code.
        const code: PolicyErrorCode =
          resolved.error.code === 'POLICY_DENIED' ? 'POLICY_WIDENING_DENIED' : 'INVALID_REQUEST';
        return fail(code, resolved.error.message);
      }

      const inserted = await deps.store.insertPolicyVersion(
        workspaceId as TenantId,
        version as PolicyVersion,
        rule,
      );
      if (!inserted.ok) return fail('CONFLICT', inserted.error.message);
      return { ok: true, value: { version, rule, createdAt: new Date(), active: true } };
    },

    async diff(actorAccountId, workspaceId, from, to) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'policy:read'))
        return fail('FORBIDDEN', 'role cannot read policies');
      const [before, after] = await Promise.all([
        deps.store.getPolicy(workspaceId as TenantId, from as PolicyVersion),
        deps.store.getPolicy(workspaceId as TenantId, to as PolicyVersion),
      ]);
      if (!before || !after) return fail('NOT_FOUND', 'one or both policy versions were not found');
      return { ok: true, value: shallowDiff(before, after) };
    },
  };
}
