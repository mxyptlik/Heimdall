-- 0010: workspaces, memberships and invitations (FE016). Additive only.
-- Owner: identity module. A workspace is a tenant; its id is the tenant id used
-- by application keys (the access.tenants row is provisioned when a key is first
-- issued, FE018). Invitations are single-use, bounded and stored as digests.
CREATE TABLE IF NOT EXISTS identity.workspaces (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'pending-deletion')),
  created_by_account_id TEXT REFERENCES identity.accounts (id),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS identity.memberships (
  id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES identity.workspaces (id),
  account_id TEXT NOT NULL REFERENCES identity.accounts (id),
  role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'developer', 'viewer')),
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'invited', 'removed')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  joined_at TIMESTAMPTZ,
  removed_at TIMESTAMPTZ,
  UNIQUE (workspace_id, account_id)
);

CREATE INDEX IF NOT EXISTS memberships_account_idx ON identity.memberships (account_id);
CREATE INDEX IF NOT EXISTS memberships_workspace_idx ON identity.memberships (workspace_id);

-- At most one active owner per workspace is enforced in the use case (last-owner
-- protection); this partial index makes two concurrent owners impossible.
CREATE UNIQUE INDEX IF NOT EXISTS memberships_single_owner_idx
  ON identity.memberships (workspace_id)
  WHERE role = 'owner' AND status = 'active';

CREATE TABLE IF NOT EXISTS identity.invitations (
  id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES identity.workspaces (id),
  email TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('admin', 'developer', 'viewer')),
  token_hash TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'sent' CHECK (status IN ('sent', 'accepted', 'revoked', 'expired')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL,
  accepted_at TIMESTAMPTZ,
  revoked_at TIMESTAMPTZ,
  invited_by_account_id TEXT REFERENCES identity.accounts (id)
);

CREATE INDEX IF NOT EXISTS invitations_workspace_idx ON identity.invitations (workspace_id);
CREATE INDEX IF NOT EXISTS invitations_email_idx ON identity.invitations (lower(email));

GRANT SELECT, INSERT, UPDATE ON identity.workspaces TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON identity.memberships TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON identity.invitations TO heimdall_app;
REVOKE DELETE ON identity.workspaces FROM heimdall_app;
REVOKE DELETE ON identity.memberships FROM heimdall_app;
REVOKE DELETE ON identity.invitations FROM heimdall_app;
