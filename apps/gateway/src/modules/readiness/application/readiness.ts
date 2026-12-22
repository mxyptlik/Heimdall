// Readiness service (FE021). Composes truthful component state from real
// configuration and keeps the public projection sanitized. Role-scoped: a
// caller needs `usage:read` to see the report at all.
import { can } from '../../identity/public.js';
import { buildReadiness, type ReadinessReport } from '../domain/readiness.js';
import { projectOnboarding, type OnboardingProgress } from '../domain/onboarding.js';

export type ReadinessErrorCode = 'FORBIDDEN';

export type ReadinessResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: ReadinessErrorCode; message: string; retryable: boolean };
    };

export interface ReadinessServiceDeps {
  readonly getMembership: (
    workspaceId: string,
    accountId: string,
  ) => Promise<{ role: 'owner' | 'admin' | 'developer' | 'viewer'; status: string } | null>;
  /** Catalog/store probes. */
  readonly hasActiveSnapshot: () => Promise<boolean>;
  readonly countServableCandidates: () => Promise<number>;
  /** Provider ids wired at startup; never keys. */
  readonly providersConfigured: () => readonly string[];
  readonly classifierConfigured: () => boolean;
  /** Whether the workspace has a ready connection (FE070 wires the source). */
  readonly workspaceConnectionsReady: (workspaceId: string) => Promise<boolean>;
  readonly now?: () => number;
}

export interface ReadinessService {
  check(
    actorAccountId: string,
    workspaceId: string,
  ): Promise<ReadinessResult<{ publicView: ReadinessReport; inferenceReady: boolean }>>;
  onboarding(
    actorAccountId: string,
    workspaceId: string,
  ): Promise<ReadinessResult<OnboardingProgress>>;
}

export interface OnboardingDeps {
  /** Real state probes, each read through the owning module. */
  readonly hasApplication: (workspaceId: string) => Promise<boolean>;
  readonly hasPublishedPolicy: (workspaceId: string) => Promise<boolean>;
  readonly hasApiKey: (workspaceId: string) => Promise<boolean>;
  /** True only if the durable activity store recorded a request for the tenant. */
  readonly hasRecordedRequest: (workspaceId: string) => Promise<boolean>;
}

export function createReadinessService(
  deps: ReadinessServiceDeps & OnboardingDeps,
): ReadinessService {
  return {
    async check(actorAccountId, workspaceId) {
      const membership = await deps.getMembership(workspaceId, actorAccountId);
      if (!membership || membership.status !== 'active') {
        return {
          ok: false,
          error: { code: 'FORBIDDEN', message: 'not a member of this workspace', retryable: false },
        };
      }
      if (!can(membership.role, 'usage:read')) {
        return {
          ok: false,
          error: { code: 'FORBIDDEN', message: 'role cannot read readiness', retryable: false },
        };
      }
      const [catalogActive, servableCandidates, connectionsReady] = await Promise.all([
        deps.hasActiveSnapshot().catch(() => false),
        deps.countServableCandidates().catch(() => 0),
        deps.workspaceConnectionsReady(workspaceId).catch(() => false),
      ]);
      const { publicView } = buildReadiness({
        catalogActive,
        servableCandidates,
        providersConfigured: deps.providersConfigured(),
        classifierConfigured: deps.classifierConfigured(),
        workspaceConnectionsReady: connectionsReady,
        ...(deps.now === undefined ? {} : { now: deps.now }),
      });
      return { ok: true, value: { publicView, inferenceReady: publicView.inferenceReady } };
    },

    async onboarding(actorAccountId, workspaceId) {
      const membership = await deps.getMembership(workspaceId, actorAccountId);
      if (!membership || membership.status !== 'active') {
        return {
          ok: false,
          error: { code: 'FORBIDDEN', message: 'not a member of this workspace', retryable: false },
        };
      }
      if (!can(membership.role, 'usage:read')) {
        return {
          ok: false,
          error: { code: 'FORBIDDEN', message: 'role cannot read onboarding', retryable: false },
        };
      }
      const [hasApplication, hasPublishedPolicy, hasApiKey, hasRecordedRequest, connectionsReady] =
        await Promise.all([
          deps.hasApplication(workspaceId).catch(() => false),
          deps.hasPublishedPolicy(workspaceId).catch(() => false),
          deps.hasApiKey(workspaceId).catch(() => false),
          // The verified-request milestone comes only from durable activity.
          deps.hasRecordedRequest(workspaceId).catch(() => false),
          deps.workspaceConnectionsReady(workspaceId).catch(() => false),
        ]);
      const progress = projectOnboarding(
        {
          hasWorkspace: true,
          hasApplication,
          hasPublishedPolicy,
          hasApiKey,
          hasRequested: hasRecordedRequest,
          hasProviderConnection: connectionsReady,
        },
        membership.role,
      );
      return { ok: true, value: progress };
    },
  };
}
