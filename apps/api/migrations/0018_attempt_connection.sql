-- Which provider account served an attempt, and why it was chosen.
-- These are snapshots, not references: deleting a connection must never delete or blank history.
ALTER TABLE core.attempts
  ADD COLUMN connection_id uuid,
  ADD COLUMN connection_provider text,
  ADD COLUMN connection_reason text,
  ADD COLUMN connection_paid_by text,
  ADD COLUMN connection_fallback boolean NOT NULL DEFAULT false;

CREATE INDEX attempts_connection ON core.attempts (connection_id)
  WHERE connection_id IS NOT NULL;
