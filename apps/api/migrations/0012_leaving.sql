-- A deleted workspace is out of reach at once. Its rows go once its last calls are paid for.
ALTER TABLE core.workspaces ADD COLUMN deleted_at timestamptz;

-- Who was given a workspace by signing up, as a fingerprint, so that deleting everything and
-- signing up again does not give a new amount to spend. Rows are kept for 30 days.
CREATE TABLE core.sign_ups (
  person bytea PRIMARY KEY,
  at     timestamptz NOT NULL DEFAULT now()
);
