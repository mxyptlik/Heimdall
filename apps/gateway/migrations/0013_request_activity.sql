-- 0013: durable activity (request/decision/attempt) read model (FE023).
-- Additive only. This adds the request-level projection the console reads:
-- one row per dispatched request, tenant-scoped, with the actual versus
-- selected candidate, status, timing, fallback flag and certainty. It carries
-- no prompt/output content, and it is written by the invocation path.
CREATE TABLE IF NOT EXISTS invocation.request_activity (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES access.tenants (id),
  application_id TEXT,
  key_public_id TEXT,
  decision_id TEXT,
  selected_candidate_id TEXT,
  actual_candidate_id TEXT,
  status TEXT NOT NULL CHECK (
    status IN ('completed', 'rejected', 'failed', 'cancelled', 'interrupted', 'uncertain', 'in_progress')
  ),
  fallback_used BOOLEAN NOT NULL DEFAULT FALSE,
  selected_tool_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at TIMESTAMPTZ,
  duration_ms INTEGER,
  reason_codes JSONB NOT NULL DEFAULT '[]'::jsonb,
  policy_version TEXT,
  catalog_revision TEXT,
  cost_certainty TEXT CHECK (cost_certainty IN ('estimated', 'reserved', 'confirmed', 'uncertain')),
  estimated_cost_minor TEXT,
  confirmed_cost_minor TEXT,
  currency TEXT,
  content_retained BOOLEAN NOT NULL DEFAULT FALSE,
  outcome TEXT
);

CREATE INDEX IF NOT EXISTS request_activity_tenant_idx
  ON invocation.request_activity (tenant_id, started_at DESC);
CREATE INDEX IF NOT EXISTS request_activity_application_idx
  ON invocation.request_activity (tenant_id, application_id, started_at DESC);
CREATE INDEX IF NOT EXISTS request_activity_status_idx
  ON invocation.request_activity (tenant_id, status, started_at DESC);

GRANT SELECT, INSERT, UPDATE ON invocation.request_activity TO heimdall_app;
REVOKE DELETE ON invocation.request_activity FROM heimdall_app;
