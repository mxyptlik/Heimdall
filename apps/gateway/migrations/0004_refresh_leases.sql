-- 0004: catalog refresh leases (T021). Additive only. Compare-and-set
-- ownership with expiry; release marks expiry (no DELETE: append-only policy
-- for operational records). Future migrations that add tables must re-grant
-- them to heimdall_app.
CREATE TABLE IF NOT EXISTS catalog.refresh_leases (
  scope TEXT PRIMARY KEY,
  owner TEXT NOT NULL,
  expires_at TIMESTAMPTZ NOT NULL,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

GRANT SELECT, INSERT, UPDATE ON catalog.refresh_leases TO heimdall_app;
REVOKE DELETE ON catalog.refresh_leases FROM heimdall_app;
