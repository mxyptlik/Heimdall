-- 0014: workspace/application limits (FE024). Additive only. Limits are the
-- enforceable caps the server checks at admission; a demo ledger never writes
-- here and a mock top-up never widens these rows.
CREATE TABLE IF NOT EXISTS access.limits (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES access.tenants (id),
  kind TEXT NOT NULL CHECK (kind IN ('hard-cap', 'soft-target', 'rate', 'concurrency')),
  scope TEXT NOT NULL CHECK (scope IN ('workspace', 'application', 'key')),
  scope_id TEXT,
  currency TEXT,
  amount_minor TEXT,
  enforced BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS limits_tenant_idx ON access.limits (tenant_id, scope, scope_id);

GRANT SELECT, INSERT, UPDATE ON access.limits TO heimdall_app;
REVOKE DELETE ON access.limits FROM heimdall_app;
