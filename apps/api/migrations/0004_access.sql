ALTER TABLE core.workspaces
  ADD COLUMN name text NOT NULL DEFAULT '',
  ADD COLUMN status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended')),
  ADD COLUMN requests_per_minute integer NOT NULL DEFAULT 600 CHECK (requests_per_minute > 0),
  ADD COLUMN concurrent_requests integer NOT NULL DEFAULT 50 CHECK (concurrent_requests > 0),
  -- Requests admitted in the clock minute that began at minute_start.
  ADD COLUMN minute_start timestamptz NOT NULL DEFAULT '-infinity',
  ADD COLUMN minute_requests integer NOT NULL DEFAULT 0;
CREATE INDEX attempts_running ON core.attempts (workspace_id) WHERE state = 'held';

-- A person. Known by the provider's permanent id, never by email address.
CREATE TABLE core.accounts (
  id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  issuer     text NOT NULL,
  subject    text NOT NULL,
  email      text NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (issuer, subject)
);

-- Signed-in browsers. Only a hash of the cookie is kept.
CREATE TABLE core.logins (
  digest     bytea PRIMARY KEY,
  account_id uuid NOT NULL REFERENCES core.accounts (id),
  created_at timestamptz NOT NULL DEFAULT now(),
  expires_at timestamptz NOT NULL
);
CREATE INDEX logins_account ON core.logins (account_id);

CREATE TABLE core.members (
  workspace_id text NOT NULL REFERENCES core.workspaces (id),
  account_id   uuid NOT NULL REFERENCES core.accounts (id),
  role         text NOT NULL CHECK (role IN ('owner', 'admin', 'developer', 'viewer')),
  created_at   timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, account_id)
);
CREATE INDEX members_account ON core.members (account_id);

CREATE TABLE core.invitations (
  workspace_id text NOT NULL REFERENCES core.workspaces (id),
  email        text NOT NULL,
  role         text NOT NULL CHECK (role IN ('owner', 'admin', 'developer', 'viewer')),
  -- Null when the operator sent it.
  invited_by   uuid REFERENCES core.accounts (id),
  expires_at   timestamptz NOT NULL,
  PRIMARY KEY (workspace_id, email)
);
CREATE INDEX invitations_email ON core.invitations (email);

-- Keys programs use. Only a hash is kept, so a lost key cannot be shown again.
CREATE TABLE core.api_keys (
  id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  workspace_id text NOT NULL REFERENCES core.workspaces (id),
  name         text NOT NULL,
  digest       bytea NOT NULL UNIQUE,
  ending       text NOT NULL,
  -- Set by HEIMDALL_API_KEY rather than created by a person.
  environment  boolean NOT NULL DEFAULT false,
  created_by   uuid REFERENCES core.accounts (id),
  created_at   timestamptz NOT NULL DEFAULT now(),
  expires_at   timestamptz,
  last_used_at timestamptz,
  revoked_at   timestamptz
);
CREATE INDEX api_keys_workspace ON core.api_keys (workspace_id);
