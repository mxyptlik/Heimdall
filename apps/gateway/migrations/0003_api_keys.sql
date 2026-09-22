-- 0003: gateway API keys (T022). Additive only. Plaintext keys never touch
-- the database: only SHA-256 hex digests are stored. Future migrations that
-- add tables must re-grant them to heimdall_app here (grants below cover
-- tables existing at apply time).
CREATE TABLE IF NOT EXISTS access.gateway_api_keys (
  key_hash TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES access.tenants (id),
  name TEXT NOT NULL,
  is_admin BOOLEAN NOT NULL DEFAULT FALSE,
  revoked_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS gateway_api_keys_tenant_idx
  ON access.gateway_api_keys (tenant_id);

GRANT SELECT, INSERT, UPDATE ON access.gateway_api_keys TO heimdall_app;
REVOKE DELETE ON access.gateway_api_keys FROM heimdall_app;
