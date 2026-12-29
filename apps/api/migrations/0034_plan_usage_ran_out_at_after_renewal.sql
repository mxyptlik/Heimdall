-- A server that does not know ran_out_at keeps the old time when it records a new run-out after
-- the plan renewed. Also clear it when a new reading arrives after the stored renewal and the
-- writer left the time untouched. Retry-schedule updates keep observed_at, so they keep it.
CREATE OR REPLACE FUNCTION core.plan_usage_clear_ran_out_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF NOT NEW.limit_reached
     OR (NEW.ran_out_at IS NOT DISTINCT FROM OLD.ran_out_at
         AND NEW.observed_at IS DISTINCT FROM OLD.observed_at
         AND OLD.renews_at <= NEW.observed_at) THEN
    NEW.ran_out_at := NULL;
  END IF;
  RETURN NEW;
END
$$;
