-- The hosted judge in shadow: who agreed to it, its verdicts, its own money and what it skipped.
-- No text is stored anywhere here. Older servers know none of this; every table that names a
-- workspace or a request is removed with it, so their deletions leave nothing behind.

-- Consent, and to which model and host it was given. NULL means off, so another model or host
-- needs asking again. judge_by has no foreign key: an older server deletes accounts without it.
ALTER TABLE core.preferences
  ADD COLUMN judge_model text,
  ADD COLUMN judge_host text,
  ADD COLUMN judge_by uuid,
  ADD COLUMN judge_at timestamptz;

-- One row for each request whose text was sent. No verdict means none came back.
CREATE TABLE core.judgements (
  request_id uuid PRIMARY KEY REFERENCES core.requests (id) ON DELETE CASCADE,
  workspace_id text NOT NULL REFERENCES core.workspaces (id) ON DELETE CASCADE,
  task text NOT NULL,
  model text,
  effort text,
  verdict text CHECK (verdict IN ('pass', 'fail', 'unsure')),
  probability real,
  sample real NOT NULL,
  judge text NOT NULL,
  host text NOT NULL,
  questions text NOT NULL,
  cost_nanos bigint,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX judgements_by_workspace ON core.judgements (workspace_id, created_at);

-- The judge's own money, a calendar month at a time. It is never part of a workspace's cap.
CREATE TABLE core.judge_budget (
  workspace_id text NOT NULL REFERENCES core.workspaces (id) ON DELETE CASCADE,
  month date NOT NULL,
  held_nanos bigint NOT NULL DEFAULT 0,
  spent_nanos bigint NOT NULL DEFAULT 0,
  PRIMARY KEY (workspace_id, month)
);
-- The same for the whole server. It names no workspace, so deleting one does not lower it.
CREATE TABLE core.judge_server_budget (
  month date PRIMARY KEY,
  held_nanos bigint NOT NULL DEFAULT 0,
  spent_nanos bigint NOT NULL DEFAULT 0
);

CREATE TABLE core.judge_skips (
  workspace_id text NOT NULL REFERENCES core.workspaces (id) ON DELETE CASCADE,
  day date NOT NULL,
  task text NOT NULL,
  model text NOT NULL,
  effort text NOT NULL,
  reason text NOT NULL,
  n integer NOT NULL DEFAULT 1,
  PRIMARY KEY (workspace_id, day, task, model, effort, reason)
);
