-- 0023: privacy-conscious product analytics (FE059). Additive only.
-- Owner: analytics module. A deliberately narrow table: an allowlisted event
-- name, an optional opaque actor and workspace id, and a small sanitized
-- property object. It carries no content column and no third-party identifier,
-- and it is first-party only. Recording is gated by configuration and consent in
-- the service, so a disabled or denied workspace writes nothing.
CREATE SCHEMA IF NOT EXISTS analytics;

CREATE TABLE IF NOT EXISTS analytics.events (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  workspace_id TEXT,
  actor_account_id TEXT,
  -- Sanitized allowlist properties only; see analytics/domain/analytics.ts.
  properties JSONB NOT NULL DEFAULT '{}'::jsonb,
  occurred_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS analytics_events_name_idx
  ON analytics.events (name, occurred_at DESC);
CREATE INDEX IF NOT EXISTS analytics_events_workspace_idx
  ON analytics.events (workspace_id, occurred_at DESC);

-- Append-only funnel data: the runtime inserts and reads, never mutates or
-- deletes an event. Retention is a separate, audited job.
GRANT SELECT, INSERT ON analytics.events TO heimdall_app;
REVOKE UPDATE ON analytics.events FROM heimdall_app;
REVOKE DELETE ON analytics.events FROM heimdall_app;
