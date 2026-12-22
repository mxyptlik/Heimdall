// Usage aggregation and limit management (FE024). Aggregates are derived from
// the canonical attempt/usage ledger; estimated, reserved, confirmed and
// uncertain spend stay separate, missing costs stay unknown (never zero), and
// mixed-currency summation is refused rather than silently added.
import { can } from '../../identity/public.js';
import { nanosToDecimalString, parseDecimalToNanos } from '@heimdall/contracts';

export type UsageErrorCode = 'FORBIDDEN' | 'INVALID_REQUEST' | 'NOT_FOUND';

export type UsageResult<T> =
  | { readonly ok: true; readonly value: T }
  | {
      readonly ok: false;
      readonly error: { code: UsageErrorCode; message: string; retryable: boolean };
    };

function fail<T>(code: UsageErrorCode, message: string): UsageResult<T> {
  return { ok: false, error: { code, message, retryable: false } };
}

export type FundingBucket = 'byok' | 'platform' | 'classifier' | 'demo';

export interface UsageLine {
  readonly dimension: 'model' | 'application' | 'key' | 'day';
  readonly key: string | null;
  readonly requests: number;
  readonly inputTokens: number | null;
  readonly outputTokens: number | null;
  readonly estimatedMinor: string | null;
  readonly reservedMinor: string | null;
  readonly confirmedMinor: string | null;
  readonly uncertainMinor: string | null;
  readonly classifierMinor: string | null;
  readonly currency: string | null;
}

export interface UsageSummary {
  readonly workspaceId: string;
  readonly from: Date;
  readonly to: Date;
  readonly timezone: string;
  readonly currency: string;
  readonly lines: UsageLine[];
  readonly unknownCostRequests: number;
  readonly mixedCurrencyDetected: boolean;
  /** Funding separation (FE070): BYOK vs platform vs classifier vs demo. */
  readonly byFunding: Readonly<Record<FundingBucket, string | null>>;
  readonly demoBalanceMinor: string | null;
  readonly demoNotice: string | null;
}

/** One row of raw accounting evidence, already tenant-scoped by the caller. */
export interface UsageEvidenceRow {
  readonly requestId: string;
  readonly modelKey: string | null;
  readonly applicationKey: string | null;
  readonly keyKey: string | null;
  readonly dayKey: string;
  readonly funding: FundingBucket;
  readonly currency: string | null;
  readonly inputTokens: number | null;
  readonly outputTokens: number | null;
  /** Exact decimal strings, already normalized; null means unknown. */
  readonly estimatedMinor: string | null;
  readonly reservedMinor: string | null;
  readonly confirmedMinor: string | null;
  readonly uncertainMinor: string | null;
  readonly classifierMinor: string | null;
}

export interface UsageReader {
  /** Bounded by caller-provided from/to; must be tenant-scoped. */
  read(
    workspaceId: string,
    from: Date,
    to: Date,
    applicationId?: string,
  ): Promise<UsageEvidenceRow[]>;
}

export interface LimitRecord {
  readonly limitId: string;
  readonly workspaceId: string;
  readonly kind: 'hard-cap' | 'soft-target' | 'rate' | 'concurrency';
  readonly scope: 'workspace' | 'application' | 'key';
  readonly scopeId: string | null;
  readonly currency: string | null;
  readonly amountMinor: string | null;
  readonly enforced: boolean;
}

export interface LimitStore {
  list(workspaceId: string): Promise<LimitRecord[]>;
  /** Restrictive-only update: the server refuses a value that widens the cap. */
  update(input: {
    workspaceId: string;
    limitId: string;
    amountMinor?: string | null;
    enabled?: boolean;
  }): Promise<LimitRecord | null>;
}

export interface UsageServiceDeps {
  readonly reader: UsageReader;
  readonly limits: LimitStore;
  readonly getMembership: (
    workspaceId: string,
    accountId: string,
  ) => Promise<{ role: 'owner' | 'admin' | 'developer' | 'viewer'; status: string } | null>;
  readonly retentionDays?: number;
  readonly demoBalanceReader?: (
    workspaceId: string,
  ) => Promise<{ balanceMinor: string; currency: string; notice: string } | null>;
}

export interface UsageService {
  summary(
    actorAccountId: string,
    workspaceId: string,
    query: {
      from?: Date;
      to?: Date;
      timezone?: string;
      dimension?: UsageLine['dimension'];
      applicationId?: string;
    },
  ): Promise<UsageResult<UsageSummary>>;
  listLimits(actorAccountId: string, workspaceId: string): Promise<UsageResult<LimitRecord[]>>;
  updateLimit(
    actorAccountId: string,
    workspaceId: string,
    input: { limitId: string; amountMinor?: string | null; enabled?: boolean },
  ): Promise<UsageResult<LimitRecord>>;
}

type Dimension = UsageLine['dimension'];

function keyFor(row: UsageEvidenceRow, dimension: Dimension): string | null {
  if (dimension === 'model') return row.modelKey;
  if (dimension === 'application') return row.applicationKey;
  if (dimension === 'key') return row.keyKey;
  return row.dayKey;
}

/**
 * Add two optional exact decimals. Postgres returns `undefined` for an absent
 * column and `null` for an explicit SQL NULL; both mean "unknown" and are treated
 * identically. Absent + absent stays unknown; present + absent is the present one.
 */
function addDecimal(a: string | null | undefined, b: string | null | undefined): string | null {
  if (a == null && b == null) return null;
  const parse = (value: string | null | undefined): bigint => {
    if (value == null) return 0n;
    // The reader's exact decimals are validated before aggregation.
    return parseDecimalToNanos(value) ?? 0n;
  };
  const total = parse(a) + parse(b);
  return nanosToDecimalString(total);
}

function addInteger(a: number | null | undefined, b: number | null | undefined): number | null {
  if (a == null && b == null) return null;
  return (a ?? 0) + (b ?? 0);
}

export function createUsageService(deps: UsageServiceDeps): UsageService {
  const retentionDays = deps.retentionDays ?? 90;

  async function membership(actorAccountId: string, workspaceId: string) {
    const found = await deps.getMembership(workspaceId, actorAccountId);
    if (!found || found.status !== 'active') {
      return fail<never>('FORBIDDEN', 'not a member of this workspace');
    }
    return { ok: true as const, value: found };
  }

  return {
    async summary(actorAccountId, workspaceId, query) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'usage:read')) {
        return fail('FORBIDDEN', 'role cannot read usage');
      }
      const now = Date.now();
      const from = query.from ?? new Date(now - retentionDays * 24 * 60 * 60 * 1000);
      const to = query.to ?? new Date(now);
      if (from.getTime() > to.getTime()) return fail('INVALID_REQUEST', 'from must be before to');
      const dimension = query.dimension ?? 'model';

      const rows = await deps.reader.read(workspaceId, from, to, query.applicationId);
      const amountFields = [
        'estimatedMinor',
        'reservedMinor',
        'confirmedMinor',
        'uncertainMinor',
        'classifierMinor',
      ] as const;
      if (
        rows.some((row) =>
          amountFields.some(
            (field) => row[field] != null && parseDecimalToNanos(row[field]!) === undefined,
          ),
        )
      ) {
        return fail('INVALID_REQUEST', 'usage evidence contains an invalid exact-decimal amount');
      }

      // Mixed-currency evidence is refused at the aggregate level rather than summed.
      const currencies = new Set(
        rows.map((row) => row.currency).filter((c): c is string => c !== null),
      );
      if (currencies.size > 1) {
        return fail(
          'INVALID_REQUEST',
          `mixed-currency usage cannot be summed (${[...currencies].sort().join(', ')})`,
        );
      }
      const currency = [...currencies][0] ?? 'USD';

      const buckets = new Map<string, UsageLine>();
      let unknownCostRequests = 0;
      const byFunding: Record<FundingBucket, string | null> = {
        byok: null,
        platform: null,
        classifier: null,
        demo: null,
      };
      for (const row of rows) {
        const key = keyFor(row, dimension);
        const bucketId = `${dimension}:${key ?? ''}`;
        const existing = buckets.get(bucketId) ?? {
          dimension,
          key,
          requests: 0,
          inputTokens: null,
          outputTokens: null,
          estimatedMinor: null,
          reservedMinor: null,
          confirmedMinor: null,
          uncertainMinor: null,
          classifierMinor: null,
          currency,
        };
        const hasAnyCost =
          row.estimatedMinor !== null ||
          row.reservedMinor !== null ||
          row.confirmedMinor !== null ||
          row.uncertainMinor !== null ||
          row.classifierMinor !== null;
        if (!hasAnyCost) unknownCostRequests += 1;
        buckets.set(bucketId, {
          ...existing,
          requests: existing.requests + 1,
          inputTokens: addInteger(existing.inputTokens, row.inputTokens),
          outputTokens: addInteger(existing.outputTokens, row.outputTokens),
          estimatedMinor: addDecimal(existing.estimatedMinor, row.estimatedMinor),
          reservedMinor: addDecimal(existing.reservedMinor, row.reservedMinor),
          confirmedMinor: addDecimal(existing.confirmedMinor, row.confirmedMinor),
          uncertainMinor: addDecimal(existing.uncertainMinor, row.uncertainMinor),
          classifierMinor: addDecimal(existing.classifierMinor, row.classifierMinor),
        });
        if (row.classifierMinor !== null) {
          byFunding.classifier = addDecimal(byFunding.classifier, row.classifierMinor);
        }
        if (row.funding === 'byok' || row.funding === 'platform' || row.funding === 'demo') {
          byFunding[row.funding] = addDecimal(byFunding[row.funding], row.confirmedMinor);
        }
      }

      const demo = deps.demoBalanceReader
        ? await deps.demoBalanceReader(workspaceId).catch(() => null)
        : null;
      return {
        ok: true,
        value: {
          workspaceId,
          from,
          to,
          timezone: query.timezone ?? 'UTC',
          currency,
          lines: [...buckets.values()].sort((a, b) => ((a.key ?? '') < (b.key ?? '') ? -1 : 1)),
          unknownCostRequests,
          mixedCurrencyDetected: false,
          byFunding,
          demoBalanceMinor: demo?.balanceMinor ?? null,
          demoNotice: demo?.notice ?? null,
        },
      };
    },

    async listLimits(actorAccountId, workspaceId) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'usage:read'))
        return fail('FORBIDDEN', 'role cannot read limits');
      return { ok: true, value: await deps.limits.list(workspaceId) };
    },

    async updateLimit(actorAccountId, workspaceId, input) {
      const member = await membership(actorAccountId, workspaceId);
      if (!member.ok) return member;
      if (!can(member.value.role, 'limits:write')) {
        return fail('FORBIDDEN', 'role cannot change limits');
      }
      if (input.amountMinor !== undefined && input.amountMinor !== null) {
        if (!/^\d+(\.\d+)?$/.test(input.amountMinor)) {
          return fail('INVALID_REQUEST', 'amountMinor must be a non-negative decimal');
        }
      }
      const existing = (await deps.limits.list(workspaceId)).find(
        (l) => l.limitId === input.limitId,
      );
      if (!existing) return fail('NOT_FOUND', 'limit not found in this workspace');
      // Restrictive-only: the cap may only be narrowed, never widened.
      //
      // Clearing the cap (`null`) is a widening — it removes the ceiling entirely —
      // so it is refused for the same reason an increase is. `undefined` is NOT the
      // same thing: it means "not supplied", which is how a caller toggles
      // `enabled` alone, and that must leave the cap untouched.
      if (existing.amountMinor !== null && input.amountMinor === null) {
        return fail(
          'INVALID_REQUEST',
          'limits may only be narrowed: clearing the cap would remove it',
        );
      }
      if (existing.amountMinor !== null && input.amountMinor != null) {
        // Compared through the canonical scaled-integer parser, not by stripping the
        // decimal point. Dot-stripping is scale-sensitive: `10.00` and `99` become
        // `1000n` and `99n`, so a ten-times widening would compare as a narrowing.
        const current = parseDecimalToNanos(existing.amountMinor);
        const next = parseDecimalToNanos(input.amountMinor);
        if (current === undefined || next === undefined) {
          return fail('INVALID_REQUEST', 'amountMinor must be a well-formed decimal');
        }
        if (next > current) {
          return fail('INVALID_REQUEST', 'limits may only be narrowed, not widened');
        }
      }
      const updated = await deps.limits.update({
        workspaceId,
        limitId: input.limitId,
        ...(input.amountMinor === undefined ? {} : { amountMinor: input.amountMinor }),
        ...(input.enabled === undefined ? {} : { enabled: input.enabled }),
      });
      if (!updated) return fail('NOT_FOUND', 'limit no longer exists');
      return { ok: true, value: updated };
    },
  };
}
