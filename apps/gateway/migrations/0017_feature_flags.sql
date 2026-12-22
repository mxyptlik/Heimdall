-- 0017: feature registry and scoped rules (FE069). Additive only.
-- Every product capability declares a flag; rules are scoped platform > region >
-- tenant > user and deny wins. Flags can never disable authorization, tenant
-- isolation, accounting integrity or other safety invariants: those capabilities
-- are declared `protected` and the resolver refuses a rule that would disable
-- them.
CREATE SCHEMA IF NOT EXISTS flags;

CREATE TABLE IF NOT EXISTS flags.registry (
  id TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  description TEXT NOT NULL,
  default_enabled BOOLEAN NOT NULL,
  protected BOOLEAN NOT NULL DEFAULT FALSE,
  dependencies JSONB NOT NULL DEFAULT '[]'::jsonb,
  enforcement_points JSONB NOT NULL DEFAULT '[]'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS flags.rules (
  id TEXT PRIMARY KEY,
  flag_id TEXT NOT NULL REFERENCES flags.registry (id),
  scope TEXT NOT NULL CHECK (scope IN ('platform', 'region', 'tenant', 'user')),
  scope_id TEXT,
  enabled BOOLEAN NOT NULL,
  reason TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 1,
  created_by TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS flags_rules_flag_idx ON flags.rules (flag_id, scope, scope_id);

-- Append-only history so the console can show previous versions and roll back.
CREATE TABLE IF NOT EXISTS flags.rule_history (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  rule_id TEXT NOT NULL,
  flag_id TEXT NOT NULL,
  scope TEXT NOT NULL,
  scope_id TEXT,
  enabled BOOLEAN NOT NULL,
  reason TEXT NOT NULL,
  revision INTEGER NOT NULL,
  actor TEXT,
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

GRANT USAGE ON SCHEMA flags TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA flags TO heimdall_app;
REVOKE DELETE ON ALL TABLES IN SCHEMA flags FROM heimdall_app;
REVOKE UPDATE ON flags.rule_history FROM heimdall_app;
