-- When a plan was first seen used up. Null unless a reading proved it; old rows stay null.
ALTER TABLE core.plan_usage ADD COLUMN ran_out_at timestamptz;

-- A server of the previous version does not know the column. Clear it in the database whenever
-- any writer records the plan as available, so an old time cannot come back after a rollback.
CREATE OR REPLACE FUNCTION core.plan_usage_clear_ran_out_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF NOT NEW.limit_reached THEN
    NEW.ran_out_at := NULL;
  END IF;
  RETURN NEW;
END
$$;

CREATE TRIGGER plan_usage_clear_ran_out_at
BEFORE UPDATE ON core.plan_usage
FOR EACH ROW EXECUTE FUNCTION core.plan_usage_clear_ran_out_at();
