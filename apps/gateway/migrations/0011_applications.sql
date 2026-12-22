-- 0011: applications and configuration bindings (FE017). Additive only.
-- Owner: identity module (control-plane resources). An application binds a
-- workload profile, an environment label and a policy version; machine keys
-- (FE018) attach to it. Environment is a label until a documented
-- per-environment policy binding exists — never an isolation claim.
CREATE TABLE IF NOT EXISTS identity.applications (
  id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES identity.workspaces (id),
  name TEXT NOT NULL,
  profile TEXT NOT NULL CHECK (profile IN ('coding-agent', 'chat', 'rag')),
  environment TEXT NOT NULL CHECK (environment IN ('development', 'staging', 'production')),
  policy_version TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
  revision INTEGER NOT NULL DEFAULT 1 CHECK (revision >= 1),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS applications_workspace_idx ON identity.applications (workspace_id);
-- One active application name per workspace; archived names are free to reuse.
CREATE UNIQUE INDEX IF NOT EXISTS applications_active_name_key
  ON identity.applications (workspace_id, lower(name))
  WHERE status = 'active';

GRANT SELECT, INSERT, UPDATE ON identity.applications TO heimdall_app;
REVOKE DELETE ON identity.applications FROM heimdall_app;
