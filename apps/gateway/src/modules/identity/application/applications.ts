// Application service (FE017). Applications are the control-plane resource that
// binds a workload profile, an environment label and a policy version; machine
// keys (FE018) attach to them. Authorization uses the FE005 matrix.
import { can } from '../domain/permissions.js';
import { identityFail, type IdentityResult } from './service.js';
import type { MembershipRef } from '../adapters/workspaces-postgres.js';
import type {
  ApplicationPatch,
  ApplicationProfile,
  ApplicationRecord,
  ApplicationStore,
  EnvironmentLabel,
} from '../adapters/applications-postgres.js';

const PROFILES: readonly ApplicationProfile[] = ['coding-agent', 'chat', 'rag'];
const ENVIRONMENTS: readonly EnvironmentLabel[] = ['development', 'staging', 'production'];

export interface ApplicationServiceDeps {
  readonly store: ApplicationStore;
  readonly getMembership: (workspaceId: string, accountId: string) => Promise<MembershipRef | null>;
  readonly now?: () => number;
}

export interface ApplicationService {
  create(input: {
    actorAccountId: string;
    workspaceId: string;
    name: string;
    profile: ApplicationProfile;
    environment: EnvironmentLabel;
  }): Promise<IdentityResult<ApplicationRecord>>;
  list(actorAccountId: string, workspaceId: string): Promise<IdentityResult<ApplicationRecord[]>>;
  get(
    actorAccountId: string,
    workspaceId: string,
    applicationId: string,
  ): Promise<IdentityResult<ApplicationRecord>>;
  update(input: {
    actorAccountId: string;
    workspaceId: string;
    applicationId: string;
    expectedRevision: number;
    patch: ApplicationPatch;
  }): Promise<IdentityResult<ApplicationRecord>>;
  archive(input: {
    actorAccountId: string;
    workspaceId: string;
    applicationId: string;
    expectedRevision: number;
  }): Promise<IdentityResult<ApplicationRecord>>;
}

export function createApplicationService(deps: ApplicationServiceDeps): ApplicationService {
  const now = deps.now ?? Date.now;

  async function membership(
    actorAccountId: string,
    workspaceId: string,
  ): Promise<IdentityResult<MembershipRef>> {
    const found = await deps.getMembership(workspaceId, actorAccountId);
    if (!found || found.status !== 'active') {
      return identityFail('FORBIDDEN', 'not a member of this workspace');
    }
    return { ok: true, value: found };
  }

  async function update(input: {
    actorAccountId: string;
    workspaceId: string;
    applicationId: string;
    expectedRevision: number;
    patch: ApplicationPatch;
  }): Promise<IdentityResult<ApplicationRecord>> {
    const member = await membership(input.actorAccountId, input.workspaceId);
    if (!member.ok) return member;
    if (!can(member.value.role, 'application:write')) {
      return identityFail('FORBIDDEN', 'role cannot modify applications');
    }
    if (!Number.isInteger(input.expectedRevision) || input.expectedRevision < 1) {
      return identityFail('INVALID_REQUEST', 'expectedRevision is required');
    }
    let patch = input.patch;
    if (patch.name !== undefined) {
      const trimmed = patch.name.trim();
      if (trimmed.length === 0 || trimmed.length > 200) {
        return identityFail('INVALID_REQUEST', 'application name must be 1-200 characters');
      }
      patch = { ...patch, name: trimmed };
    }
    if (patch.environment !== undefined && !ENVIRONMENTS.includes(patch.environment)) {
      return identityFail('INVALID_REQUEST', 'unknown environment label');
    }
    const result = await deps.store.update({
      workspaceId: input.workspaceId,
      applicationId: input.applicationId,
      patch,
      expectedRevision: input.expectedRevision,
      nowMs: now(),
    });
    if (result.ok) return { ok: true, value: result.value };
    if (result.reason === 'stale') {
      return identityFail('STALE_REVISION', 'application was modified by someone else');
    }
    if (result.reason === 'duplicate-name') {
      return identityFail('CONFLICT', 'an active application with that name already exists');
    }
    return identityFail('NOT_FOUND', 'application not found');
  }

  return {
    async create({ actorAccountId, workspaceId, name, profile, environment }) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'application:write')) {
        return identityFail('FORBIDDEN', 'role cannot create applications');
      }
      const trimmed = name.trim();
      if (trimmed.length === 0 || trimmed.length > 200) {
        return identityFail('INVALID_REQUEST', 'application name must be 1-200 characters');
      }
      if (!PROFILES.includes(profile)) {
        return identityFail('INVALID_REQUEST', `profile must be one of ${PROFILES.join(', ')}`);
      }
      if (!ENVIRONMENTS.includes(environment)) {
        return identityFail(
          'INVALID_REQUEST',
          `environment must be one of ${ENVIRONMENTS.join(', ')}`,
        );
      }
      const created = await deps.store.create({
        workspaceId,
        name: trimmed,
        profile,
        environment,
        nowMs: now(),
      });
      if (created === 'duplicate-name') {
        return identityFail('CONFLICT', 'an active application with that name already exists');
      }
      return { ok: true, value: created };
    },

    async list(actorAccountId, workspaceId) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'application:read')) {
        return identityFail('FORBIDDEN', 'role cannot read applications');
      }
      return { ok: true, value: await deps.store.list(workspaceId) };
    },

    async get(actorAccountId, workspaceId, applicationId) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'application:read')) {
        return identityFail('FORBIDDEN', 'role cannot read applications');
      }
      const application = await deps.store.get(workspaceId, applicationId);
      if (!application) return identityFail('NOT_FOUND', 'application not found');
      return { ok: true, value: application };
    },

    update,

    async archive(input) {
      return update({ ...input, patch: { status: 'archived' } });
    },
  };
}
