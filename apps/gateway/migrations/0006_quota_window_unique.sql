-- 0006: idempotent quota windows (T022 repair). Additive only.
-- First merges any pre-existing duplicate windows per tenant (keeping the
-- earliest row, summing used spend, keeping the largest grant), then enforces
-- uniqueness so concurrent initialization cannot fork accounting.
DO $$
DECLARE
  dup RECORD;
BEGIN
  FOR dup IN
    SELECT tenant_id, window_start, window_end, min(id) AS keep_id
    FROM access.quota_reservations
    GROUP BY tenant_id, window_start, window_end
    HAVING count(*) > 1
  LOOP
    UPDATE access.quota_reservations AS target
    SET used = target.used + merged.used_sum,
        granted = GREATEST(target.granted, merged.granted_max)
    FROM (
      SELECT sum(used) AS used_sum, max(granted) AS granted_max
      FROM access.quota_reservations
      WHERE tenant_id = dup.tenant_id
        AND window_start = dup.window_start
        AND window_end = dup.window_end
        AND id <> dup.keep_id
    ) AS merged
    WHERE target.id = dup.keep_id;
    DELETE FROM access.quota_reservations
    WHERE tenant_id = dup.tenant_id
      AND window_start = dup.window_start
      AND window_end = dup.window_end
      AND id <> dup.keep_id;
  END LOOP;
END
$$;

ALTER TABLE access.quota_reservations
  ADD CONSTRAINT quota_reservations_window_unique UNIQUE (tenant_id, window_start, window_end);
