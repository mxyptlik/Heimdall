-- When a plan was first seen used up. Null unless a reading proved it; old rows stay null.
ALTER TABLE core.plan_usage ADD COLUMN ran_out_at timestamptz;
