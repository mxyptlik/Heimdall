// Analytics adapter and service (FE059). The service is the only writer: it
// applies the allowlist and the consent gate before any row is inserted, so a
// caller cannot bypass either by passing a raw event.
import type pg from 'pg';
import {
  isAnalyticsEvent,
  sanitizeProperties,
  shouldRecord,
  countsAsRevenue,
  type AnalyticsConfig,
  type AnalyticsEvent,
} from '../domain/analytics.js';

export interface AnalyticsStore {
  insert(input: {
    eventId: string;
    name: AnalyticsEvent;
    workspaceId: string | null;
    actorAccountId: string | null;
    properties: Record<string, string | number | boolean>;
  }): Promise<void>;
  counts(name: AnalyticsEvent, sinceIso: string): Promise<number>;
  funnel(sinceIso: string): Promise<{ name: string; count: number }[]>;
}

export function createAnalyticsStore(pool: pg.Pool): AnalyticsStore {
  return {
    async insert(input) {
      await pool.query(
        `INSERT INTO analytics.events (id, name, workspace_id, actor_account_id, properties)
         VALUES ($1,$2,$3,$4,$5)`,
        [
          input.eventId,
          input.name,
          input.workspaceId,
          input.actorAccountId,
          JSON.stringify(input.properties),
        ],
      );
    },

    async counts(name, sinceIso) {
      const result = await pool.query(
        `SELECT count(*)::int AS n FROM analytics.events WHERE name = $1 AND occurred_at >= $2`,
        [name, sinceIso],
      );
      return Number((result.rows[0] as { n: number }).n);
    },

    async funnel(sinceIso) {
      const result = await pool.query(
        `SELECT name, count(*)::int AS n FROM analytics.events
          WHERE occurred_at >= $1 GROUP BY name ORDER BY n DESC`,
        [sinceIso],
      );
      return result.rows.map((row) => {
        const r = row as { name: string; n: number };
        return { name: r.name, count: Number(r.n) };
      });
    },
  };
}

export interface AnalyticsServiceDeps {
  readonly store: AnalyticsStore;
  readonly config: AnalyticsConfig;
  readonly idFactory?: () => string;
  readonly now?: () => Date;
}

export interface AnalyticsService {
  record(input: {
    name: string;
    workspaceId?: string | null;
    actorAccountId?: string | null;
    properties?: unknown;
  }): Promise<{ recorded: boolean; reason?: string }>;
  /** First-party funnel counts; never includes content or a revenue figure. */
  summary(
    sinceDays: number,
  ): Promise<{ lines: { name: string; count: number }[]; revenueEvents: 0 }>;
}

export function createAnalyticsService(deps: AnalyticsServiceDeps): AnalyticsService {
  const idFactory = deps.idFactory ?? (() => `evt_${cryptoId()}`);
  const now = deps.now ?? (() => new Date());

  return {
    async record(input) {
      if (!shouldRecord(deps.config)) {
        return { recorded: false, reason: 'analytics disabled or consent not granted' };
      }
      if (!isAnalyticsEvent(input.name)) {
        // An unknown event name is refused, not coerced: the allowlist is closed.
        return { recorded: false, reason: 'event name is not on the allowlist' };
      }
      const properties = sanitizeProperties(input.properties ?? {});
      await deps.store.insert({
        eventId: idFactory(),
        name: input.name,
        workspaceId: input.workspaceId ?? null,
        actorAccountId: input.actorAccountId ?? null,
        properties,
      });
      return { recorded: true };
    },

    async summary(sinceDays) {
      const since = new Date(now().getTime() - sinceDays * 24 * 60 * 60 * 1000).toISOString();
      const lines = await deps.store.funnel(since);
      // A demonstration payment is never revenue; this surface reports none.
      return { lines, revenueEvents: 0 };
    },
  };
}

/** Exposed for tests that assert the demo-payment rule directly. */
export { countsAsRevenue };

function cryptoId(): string {
  return globalThis.crypto.randomUUID().replace(/-/g, '').slice(0, 20);
}
