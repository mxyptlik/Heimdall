-- 0019: signup admission controls (FE071). Additive only.
-- Admission is enforced at verified Heimdall bootstrap, not merely at the IdP: a
-- user created directly in the identity provider still cannot bypass it. Default
-- is invite-only until the founder changes it. Email matching is conservative —
-- stored verbatim, compared case-insensitively only; dots and plus suffixes are
-- never stripped.
CREATE SCHEMA IF NOT EXISTS admission;

CREATE TABLE IF NOT EXISTS admission.config (
  id TEXT PRIMARY KEY,
  mode TEXT NOT NULL CHECK (mode IN ('invite-only', 'open')),
  updated_by TEXT,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS admission.allowlist (
  email TEXT PRIMARY KEY,
  added_by TEXT,
  note TEXT,
  added_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  removed_at TIMESTAMPTZ
);

-- Every admission decision (grant or deny) is audited with its reason.
CREATE TABLE IF NOT EXISTS admission.audit (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  email TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('admitted', 'denied')),
  reason TEXT NOT NULL,
  mode TEXT NOT NULL,
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO admission.config (id, mode)
VALUES ('default', 'invite-only')
ON CONFLICT (id) DO NOTHING;

GRANT USAGE ON SCHEMA admission TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA admission TO heimdall_app;
REVOKE DELETE ON ALL TABLES IN SCHEMA admission FROM heimdall_app;
REVOKE UPDATE ON admission.audit FROM heimdall_app;
