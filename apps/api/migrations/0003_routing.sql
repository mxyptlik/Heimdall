-- Why each model was chosen, fixed at the moment of choosing. Costs live in core.attempts.
ALTER TABLE core.requests ADD COLUMN decision jsonb;

-- The model each conversation is staying on.
CREATE TABLE core.sessions (
  workspace_id text NOT NULL REFERENCES core.workspaces (id),
  key          bytea NOT NULL,
  model        text NOT NULL,
  effort       text,
  task         text,
  used_at      timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, key)
);
CREATE INDEX sessions_used ON core.sessions (used_at);

-- How a request turned out, as reported afterwards. This is what later learning is built on.
CREATE TABLE core.outcomes (
  request_id uuid NOT NULL REFERENCES core.requests (id),
  source     text NOT NULL CHECK (source IN ('tests', 'user', 'judge')),
  result     text NOT NULL CHECK (result IN ('success', 'failure')),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (request_id, source)
);
