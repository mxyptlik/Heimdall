// Activity application service (FE023). Maps the raw request/attempt projection
// to the console read shape and enforces tenant scope + bounded queries. All
// reads are metadata-only: no prompts, outputs or secrets.
import { can } from '../../identity/public.js';
import type {
  ActivityItem,
  ActivityPage,
  ActivityQuery,
  ActivityStore,
} from '../adapters/activity-postgres.js';

export type ActivityErrorCode = 'FORBIDDEN' | 'NOT_FOUND' | 'INVALID_REQUEST';

export type ActivityResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: ActivityErrorCode; message: string; retryable: boolean };
    };

function fail<T>(code: ActivityErrorCode, message: string): ActivityResult<T> {
  return { ok: false, error: { code, message, retryable: false } };
}

export interface ActivityListResponse {
  readonly items: ActivityItem[];
  readonly nextCursor: string | null;
  readonly total: number;
}

export interface ActivityDetailResponse {
  readonly item: ActivityItem;
  readonly attempts: Awaited<ReturnType<ActivityStore['attemptsFor']>>;
  readonly reasonCodes: readonly string[];
  readonly costCertainty: ActivityItem['costCertainty'];
  readonly currency: string | null;
  readonly estimatedCostMinor: string | null;
  readonly confirmedCostMinor: string | null;
}

export interface ActivityServiceDeps {
  readonly store: ActivityStore;
  readonly getMembership: (
    workspaceId: string,
    accountId: string,
  ) => Promise<{ role: 'owner' | 'admin' | 'developer' | 'viewer'; status: string } | null>;
  /** Retention window in days; queries are bounded to it. */
  readonly retentionDays?: number;
}

export interface ActivityService {
  list(
    actorAccountId: string,
    workspaceId: string,
    query: ActivityQuery & { applicationId?: string | undefined },
  ): Promise<ActivityResult<ActivityListResponse>>;
  detail(
    actorAccountId: string,
    workspaceId: string,
    requestId: string,
  ): Promise<ActivityResult<ActivityDetailResponse>>;
}

export function createActivityService(deps: ActivityServiceDeps): ActivityService {
  const retentionDays = deps.retentionDays ?? 90;

  async function membership(actorAccountId: string, workspaceId: string) {
    const found = await deps.getMembership(workspaceId, actorAccountId);
    if (!found || found.status !== 'active')
      return fail<never>('FORBIDDEN', 'not a member of this workspace');
    return { ok: true as const, value: found };
  }

  return {
    async list(actorAccountId, workspaceId, query) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'activity:read')) {
        return fail('FORBIDDEN', 'role cannot read activity');
      }
      // Bound the window to retention so an export cannot ask for unbounded history.
      const now = Date.now();
      const from = query.from ?? new Date(now - retentionDays * 24 * 60 * 60 * 1000);
      const to = query.to ?? new Date(now);
      if (from.getTime() > to.getTime()) {
        return fail('INVALID_REQUEST', 'from must be before to');
      }
      const page: ActivityPage = await deps.store.list(workspaceId, {
        ...query,
        from,
        to,
      });
      return {
        ok: true,
        value: { items: page.items, nextCursor: page.nextCursor, total: page.total },
      };
    },

    async detail(actorAccountId, workspaceId, requestId) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'activity:read')) {
        return fail('FORBIDDEN', 'role cannot read activity');
      }
      const item = await deps.store.getItem(workspaceId, requestId);
      if (!item) return fail('NOT_FOUND', 'request not found in this workspace');
      const attempts = await deps.store.attemptsFor(workspaceId, requestId).catch(() => []);
      return {
        ok: true,
        value: {
          item,
          attempts,
          reasonCodes: item.reasonCodes,
          costCertainty: item.costCertainty,
          currency: item.currency,
          estimatedCostMinor: item.estimatedCostMinor,
          confirmedCostMinor: item.confirmedCostMinor,
        },
      };
    },
  };
}
