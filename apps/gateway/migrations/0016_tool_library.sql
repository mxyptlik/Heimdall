-- 0016: versioned tool library (FE022). Additive only.
-- Definitions and metadata only: Heimdall selects tools and never executes them.
-- Saving a definition grants no runtime tool authorization; the caller remains
-- the executor. No provider secrets or executable payloads are stored here.
CREATE SCHEMA IF NOT EXISTS tools;

CREATE TABLE IF NOT EXISTS tools.tool_definitions (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES access.tenants (id),
  application_id TEXT,
  tool_id TEXT NOT NULL,
  version TEXT NOT NULL,
  description TEXT NOT NULL,
  input_schema JSONB NOT NULL DEFAULT '{}'::jsonb,
  side_effect TEXT NOT NULL CHECK (side_effect IN ('read', 'write', 'external')),
  essential BOOLEAN NOT NULL DEFAULT FALSE,
  bundle TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, tool_id, version)
);

CREATE INDEX IF NOT EXISTS tool_definitions_tenant_idx
  ON tools.tool_definitions (tenant_id, tool_id);

GRANT USAGE ON SCHEMA tools TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA tools TO heimdall_app;
REVOKE DELETE ON ALL TABLES IN SCHEMA tools FROM heimdall_app;
REVOKE UPDATE ON tools.tool_definitions FROM heimdall_app;
