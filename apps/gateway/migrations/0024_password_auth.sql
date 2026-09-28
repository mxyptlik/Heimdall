-- 0024: local password credentials and short-lived email challenges.
-- The challenge code itself is never stored; only its keyed digest is.
CREATE TABLE IF NOT EXISTS identity.password_credentials (
  account_id TEXT PRIMARY KEY REFERENCES identity.accounts (id),
  password_hash TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS identity.email_challenges (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL REFERENCES identity.accounts (id),
  purpose TEXT NOT NULL CHECK (purpose IN ('verify-email', 'password-recovery')),
  code_digest TEXT NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  consumed_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS email_challenges_account_idx
  ON identity.email_challenges (account_id, purpose, created_at DESC);

GRANT SELECT, INSERT, UPDATE ON identity.password_credentials TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON identity.email_challenges TO heimdall_app;
REVOKE DELETE ON identity.password_credentials FROM heimdall_app;
REVOKE DELETE ON identity.email_challenges FROM heimdall_app;
