-- Keep the committed task id with the other committed auto-pin fields, so a pending write
-- never exposes another request's task and a stale-CAS success keeps its own task.

ALTER TABLE core.sessions
  ADD COLUMN committed_task_id uuid REFERENCES core.tasks (id) ON DELETE SET NULL;

UPDATE core.sessions
SET committed_task_id = task_id
WHERE written_by_request IS NULL;
