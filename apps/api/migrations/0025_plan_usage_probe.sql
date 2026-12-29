-- Monotonic plan usage writes: background refreshes only replace the row they read.
ALTER TABLE core.plan_usage
  ADD COLUMN IF NOT EXISTS revision bigint NOT NULL DEFAULT 0;
