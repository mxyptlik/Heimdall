-- 0005: invocation idempotency payloads, leases, and result replay (T023).
-- Additive only. Claims bind an idempotency key to a canonical payload hash
-- so same-key/different-payload is an explicit conflict, never a silent
-- reuse. Leases bound claim ownership with expiry for crash recovery.
-- Result content replays only with explicit transient retention plus TTL.
CREATE TABLE IF NOT EXISTS invocation.result_content (
  attempt_id TEXT PRIMARY KEY REFERENCES invocation.attempts (id),
  content JSONB NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL,
  stored_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS result_content_expiry_idx
  ON invocation.result_content (expires_at);

ALTER TABLE invocation.invocation_claims
  ADD COLUMN IF NOT EXISTS payload_hash TEXT,
  ADD COLUMN IF NOT EXISTS lease_owner TEXT,
  ADD COLUMN IF NOT EXISTS lease_expires_at TIMESTAMPTZ;

GRANT SELECT, INSERT, UPDATE ON invocation.result_content TO heimdall_app;
REVOKE DELETE ON invocation.result_content FROM heimdall_app;
