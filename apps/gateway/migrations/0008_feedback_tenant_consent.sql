-- 0008: feedback tenant isolation and consent (T033). Additive only.

ALTER TABLE feedback.outcome_events ADD COLUMN IF NOT EXISTS tenant_id TEXT REFERENCES access.tenants (id);
ALTER TABLE feedback.outcome_events ADD COLUMN IF NOT EXISTS consent BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE feedback.outcome_events ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT now();

-- Backfill tenant_id from decision_metadata where possible (for existing rows, if any)
-- New rows must provide tenant_id explicitly.

CREATE INDEX IF NOT EXISTS outcome_events_tenant_idx ON feedback.outcome_events (tenant_id);
CREATE INDEX IF NOT EXISTS outcome_events_decision_idx ON feedback.outcome_events (decision_id);
CREATE INDEX IF NOT EXISTS outcome_events_attempt_idx ON feedback.outcome_events (attempt_id);

-- Ensure event_key is tenant-scoped for isolation? Keep global unique but add tenant check in app.
-- No change to uniqueness constraint; app enforces tenant isolation on read.

-- Update grants for new columns
GRANT SELECT, INSERT, UPDATE ON feedback.outcome_events TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON feedback.aggregate_versions TO heimdall_app;
