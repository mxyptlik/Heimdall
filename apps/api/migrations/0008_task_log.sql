-- The pieces of work in each conversation, in order. Kinds of work only, never what was said.
CREATE TABLE core.tasks (
  id           uuid PRIMARY KEY,
  workspace_id text NOT NULL REFERENCES core.workspaces (id),
  -- A random name, so that nothing about the conversation can be worked out from it.
  conversation uuid NOT NULL,
  number       integer NOT NULL CHECK (number > 0),
  -- Null when it was not recognised.
  kind         text,
  -- `next` uses what the work before it made. Null when that is not known.
  started_as   text CHECK (started_as IN ('first', 'next', 'unrelated')),
  -- How sure the decision model was of the kind.
  sure         real,
  messages     integer NOT NULL CHECK (messages >= 0),
  started_at   timestamptz NOT NULL DEFAULT now(),
  last_used_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (conversation, number)
);
CREATE INDEX tasks_workspace ON core.tasks (workspace_id, last_used_at);

-- Which work a request was for. Its models, costs and results are already kept per request.
ALTER TABLE core.requests ADD COLUMN task_id uuid REFERENCES core.tasks (id) ON DELETE SET NULL;
CREATE INDEX requests_task ON core.requests (task_id) WHERE task_id IS NOT NULL;

-- The work going on in a conversation now.
ALTER TABLE core.sessions ADD COLUMN task_id uuid REFERENCES core.tasks (id) ON DELETE SET NULL;
CREATE INDEX sessions_task ON core.sessions (task_id) WHERE task_id IS NOT NULL;
