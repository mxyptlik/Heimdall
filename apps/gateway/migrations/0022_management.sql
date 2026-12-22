-- 0022: audit trail, retention policy and data-control jobs (FE025).
-- Additive only. Owner: management/privacy.
--
-- The audit table is append-only: a security-relevant change records the actor,
-- the resource and the fact of the change, never the secret values. The audit
-- reader is scoped; the runtime may insert and update (to mark a job finished)
-- but can never delete an audit row.
CREATE SCHEMA IF NOT EXISTS management;

CREATE TABLE IF NOT EXISTS management.audit_events (
  id TEXT PRIMARY KEY,
  workspace_id TEXT REFERENCES identity.workspaces (id),
  actor_account_id TEXT REFERENCES identity.accounts (id),
  action TEXT NOT NULL,
  resource_type TEXT NOT NULL,
  resource_id TEXT,
  -- A short, non-sensitive summary. Never a key, token, password or prompt.
  detail JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS audit_events_workspace_idx
  ON management.audit_events (workspace_id, created_at DESC);
CREATE INDEX IF NOT EXISTS audit_events_actor_idx
  ON management.audit_events (actor_account_id, created_at DESC);
CREATE INDEX IF NOT EXISTS audit_events_action_idx
  ON management.audit_events (workspace_id, action, created_at DESC);

-- Data-control jobs: export and deletion. A job is durable and observable so a
-- UI can show real status and errors rather than a generic success message.
CREATE TABLE IF NOT EXISTS management.data_jobs (
  id TEXT PRIMARY KEY,
  workspace_id TEXT REFERENCES identity.workspaces (id),
  requested_by_account_id TEXT NOT NULL REFERENCES identity.accounts (id),
  kind TEXT NOT NULL CHECK (kind IN ('export', 'deletion')),
  status TEXT NOT NULL DEFAULT 'pending' CHECK (
    status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')
  ),
  -- Export payload lives here (redacted projection, no secrets) so a status
  -- read can hand back exactly what was produced. Null until the job succeeds.
  result JSONB,
  error TEXT,
  attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS data_jobs_workspace_idx
  ON management.data_jobs (workspace_id, created_at DESC);

-- Retention configuration. A row is the workspace's effective window; absence
-- means the platform default. The value actually bounds reads in the storage
-- layer rather than being a UI-only toggle.
CREATE TABLE IF NOT EXISTS management.retention_policy (
  workspace_id TEXT PRIMARY KEY REFERENCES identity.workspaces (id),
  activity_days INTEGER NOT NULL DEFAULT 90 CHECK (activity_days BETWEEN 1 AND 3650),
  audit_days INTEGER NOT NULL DEFAULT 365 CHECK (audit_days BETWEEN 1 AND 3650),
  updated_by_account_id TEXT REFERENCES identity.accounts (id),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Workspace lifecycle: a deletion request moves through pending-deletion; only
-- after the deletion job succeeds does the status become closed. The status
-- already exists on identity.workspaces, so no new column is needed here.
CREATE TABLE IF NOT EXISTS management.closure_requests (
  id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES identity.workspaces (id),
  requested_by_account_id TEXT NOT NULL REFERENCES identity.accounts (id),
  reason TEXT,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'completed', 'cancelled')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  completed_at TIMESTAMPTZ,
  UNIQUE (workspace_id)
);

GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA management TO heimdall_app;
-- Audit rows, jobs and closure history are never deleted by the runtime: retention
-- enforcement and account deletion are the only paths and they are audited.
REVOKE DELETE ON ALL TABLES IN SCHEMA management FROM heimdall_app;

-- A completed closure moves the workspace to 'closed'. The original 0010 check
-- did not include that value, so widen it here rather than pretending the state
-- cannot be reached. Forward-only: the constraint is replaced, never dropped.
ALTER TABLE identity.workspaces DROP CONSTRAINT IF EXISTS workspaces_status_check;
ALTER TABLE identity.workspaces ADD CONSTRAINT workspaces_status_check
  CHECK (status IN ('active', 'suspended', 'pending-deletion', 'closed'));
