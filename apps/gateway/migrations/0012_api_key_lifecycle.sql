-- 0012: customer API-key lifecycle (FE018). Additive only.
-- Existing tenant-only keys keep working: the new columns are nullable, so a key
-- with no application_id behaves as before (default application path). Secrets
-- remain digest-only; public_id/prefix are safe display metadata.
ALTER TABLE access.gateway_api_keys ADD COLUMN IF NOT EXISTS public_id TEXT;
ALTER TABLE access.gateway_api_keys ADD COLUMN IF NOT EXISTS prefix TEXT;
ALTER TABLE access.gateway_api_keys ADD COLUMN IF NOT EXISTS application_id TEXT;
ALTER TABLE access.gateway_api_keys ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;
ALTER TABLE access.gateway_api_keys ADD COLUMN IF NOT EXISTS last_used_at TIMESTAMPTZ;
ALTER TABLE access.gateway_api_keys ADD COLUMN IF NOT EXISTS created_by_account_id TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS gateway_api_keys_public_id_key
  ON access.gateway_api_keys (public_id) WHERE public_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS gateway_api_keys_scope_idx
  ON access.gateway_api_keys (tenant_id, application_id);
