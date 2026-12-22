-- 0018: customer provider connections and encrypted secret store (FE070).
-- Additive only. Secrets are stored WRAPPED by authenticated encryption behind a
-- secret-store interface; the database holds only ciphertext, never plaintext.
-- Provider/model identity is separate from endpoint configuration. Funding mode is
-- explicit: BYOK by default; platform-funded requires its own credentials/ledger
-- and is default-off.
CREATE SCHEMA IF NOT EXISTS connections;

CREATE TABLE IF NOT EXISTS connections.connections (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES access.tenants (id),
  application_id TEXT,
  provider TEXT NOT NULL CHECK (provider IN ('openrouter', 'openai', 'anthropic', 'openai-compatible')),
  label TEXT NOT NULL,
  base_url TEXT,
  models JSONB NOT NULL DEFAULT '[]'::jsonb,
  status TEXT NOT NULL DEFAULT 'unverified' CHECK (status IN ('unverified', 'ready', 'invalid', 'revoked')),
  funding_mode TEXT NOT NULL DEFAULT 'byok' CHECK (funding_mode IN ('byok', 'platform')),
  secret_version INTEGER NOT NULL DEFAULT 1 CHECK (secret_version >= 1),
  created_by_account_id TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  last_tested_at TIMESTAMPTZ,
  last_test_result TEXT
);

CREATE INDEX IF NOT EXISTS connections_tenant_idx ON connections.connections (tenant_id, application_id);

-- Ciphertext only. key_id names the wrapping key version so rotation of the
-- wrapping key is possible without touching every row at once.
CREATE TABLE IF NOT EXISTS connections.secrets (
  connection_id TEXT PRIMARY KEY REFERENCES connections.connections (id),
  key_id TEXT NOT NULL,
  nonce TEXT NOT NULL,
  ciphertext TEXT NOT NULL,
  auth_tag TEXT NOT NULL,
  version INTEGER NOT NULL DEFAULT 1,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Append-only audit of connection changes; never records secret material.
CREATE TABLE IF NOT EXISTS connections.audit (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  connection_id TEXT NOT NULL,
  tenant_id TEXT NOT NULL,
  action TEXT NOT NULL,
  actor_account_id TEXT,
  detail TEXT,
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

GRANT USAGE ON SCHEMA connections TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA connections TO heimdall_app;
REVOKE DELETE ON ALL TABLES IN SCHEMA connections FROM heimdall_app;
REVOKE UPDATE ON connections.audit FROM heimdall_app;
