-- 0009: identity, sessions and login-state (FE015). Additive only.
-- Owner: identity module. Credentials (password hashes, verification, recovery,
-- MFA secrets) belong to the identity provider and are never stored here; this
-- schema stores the Heimdall-owned profile, the linked external identities and
-- the browser sessions.
CREATE SCHEMA IF NOT EXISTS identity;

CREATE TABLE IF NOT EXISTS identity.accounts (
  id TEXT PRIMARY KEY,
  primary_email TEXT NOT NULL,
  email_verified_at TIMESTAMPTZ,
  full_name TEXT NOT NULL,
  display_name TEXT,
  company TEXT,
  role TEXT,
  intended_use TEXT,
  bio TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'closed')),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Email uniqueness is conservative: stored verbatim (no dot/plus stripping).
CREATE UNIQUE INDEX IF NOT EXISTS accounts_primary_email_key
  ON identity.accounts (lower(primary_email));

CREATE TABLE IF NOT EXISTS identity.external_identities (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL REFERENCES identity.accounts (id),
  provider TEXT NOT NULL,
  subject TEXT NOT NULL,
  email TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (provider, subject)
);

CREATE INDEX IF NOT EXISTS external_identities_account_idx
  ON identity.external_identities (account_id);

CREATE TABLE IF NOT EXISTS identity.sessions (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL REFERENCES identity.accounts (id),
  token_hash TEXT NOT NULL UNIQUE,
  csrf_token TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL,
  revoked_at TIMESTAMPTZ,
  last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  user_agent TEXT,
  ip_hash TEXT
);

CREATE INDEX IF NOT EXISTS sessions_account_idx ON identity.sessions (account_id);
CREATE INDEX IF NOT EXISTS sessions_expiry_idx ON identity.sessions (expires_at);

-- Short-lived OIDC state: state/nonce/PKCE verifier and the validated return
-- destination. Single-use; claimed by setting consumed_at.
CREATE TABLE IF NOT EXISTS identity.login_states (
  state TEXT PRIMARY KEY,
  provider TEXT NOT NULL,
  nonce TEXT NOT NULL,
  code_verifier TEXT NOT NULL,
  return_to TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  expires_at TIMESTAMPTZ NOT NULL,
  consumed_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS login_states_expiry_idx ON identity.login_states (expires_at);

-- Least-privilege grants: append/update the mutable lifecycle state, never delete.
GRANT USAGE ON SCHEMA identity TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA identity TO heimdall_app;
REVOKE DELETE ON ALL TABLES IN SCHEMA identity FROM heimdall_app;
-- External identity links are append-only.
REVOKE UPDATE ON identity.external_identities FROM heimdall_app;
