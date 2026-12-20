-- 0024: a leading-time index for cross-tenant activity counts (W18 review finding).
-- Additive only.
--
-- The operator overview counts requests in a trailing 24-hour window across ALL
-- tenants. Every existing index on invocation.request_activity begins with
-- tenant_id, so that count could not use any of them and scanned the whole table —
-- which grows one row per dispatched request and is never physically pruned. The
-- overview is read on each `/admin` navigation, so the scan was per page load.
--
-- A new migration rather than an edit to 0013: that migration has already been
-- applied, and editing an applied migration would leave existing databases without
-- the index while appearing to have it.
CREATE INDEX IF NOT EXISTS request_activity_started_idx
  ON invocation.request_activity (started_at DESC);
