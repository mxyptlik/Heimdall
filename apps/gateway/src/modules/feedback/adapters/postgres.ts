// Feedback Postgres adapter (T033). Tenant-isolated, deduped, consent-aware.

import type pg from 'pg';
import type { OutcomeFeedback } from '../domain/outcome.js';
import type { FeedbackStore } from '../application/feedback.js';

export function createFeedbackStore(pool: pg.Pool): FeedbackStore {
  return {
    async findByEventKey(eventKey: string): Promise<OutcomeFeedback | null> {
      const rows = await pool.query(
        `SELECT event_key, tenant_id, decision_id, attempt_id, label, payload, consent, received_at
         FROM feedback.outcome_events WHERE event_key = $1`,
        [eventKey],
      );
      const row = rows.rows[0] as
        | {
            event_key: string;
            tenant_id: string;
            decision_id: string | null;
            attempt_id: string | null;
            label: string;
            payload: unknown;
            consent: boolean;
            received_at: string;
          }
        | undefined;
      if (!row) return null;
      return {
        eventKey: row.event_key,
        tenantId: row.tenant_id,
        label: row.label as never,
        payload: row.payload as Record<string, unknown>,
        consent: row.consent,
        ...(row.decision_id ? { decisionId: row.decision_id } : {}),
        ...(row.attempt_id ? { attemptId: row.attempt_id } : {}),
        receivedAt: row.received_at,
      };
    },

    async insert(feedback: OutcomeFeedback): Promise<void> {
      await pool.query(
        `INSERT INTO feedback.outcome_events (event_key, tenant_id, decision_id, attempt_id, label, payload, consent)
         VALUES ($1, $2, $3, $4, $5, $6, $7)`,
        [
          feedback.eventKey,
          feedback.tenantId,
          feedback.decisionId ?? null,
          feedback.attemptId ?? null,
          feedback.label,
          JSON.stringify(feedback.payload),
          feedback.consent,
        ],
      );
    },

    async listByTenant(tenantId: string): Promise<OutcomeFeedback[]> {
      const rows = await pool.query(
        `SELECT event_key, tenant_id, decision_id, attempt_id, label, payload, consent, received_at
         FROM feedback.outcome_events WHERE tenant_id = $1 ORDER BY received_at`,
        [tenantId],
      );
      return (
        rows.rows as {
          event_key: string;
          tenant_id: string;
          decision_id: string | null;
          attempt_id: string | null;
          label: string;
          payload: unknown;
          consent: boolean;
          received_at: string;
        }[]
      ).map((row) => ({
        eventKey: row.event_key,
        tenantId: row.tenant_id,
        label: row.label as never,
        payload: row.payload as Record<string, unknown>,
        consent: row.consent,
        ...(row.decision_id ? { decisionId: row.decision_id } : {}),
        ...(row.attempt_id ? { attemptId: row.attempt_id } : {}),
        receivedAt: row.received_at,
      }));
    },
  };
}
