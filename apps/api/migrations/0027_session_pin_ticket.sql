-- Keep each conversation's last committed connection separate from a request's pending
-- write, and order auto-pin writes by request ticket so a stale or failed request can never
-- overwrite or erase a newer request's pin.

ALTER TABLE core.session_connections
  ADD COLUMN committed_connection_id uuid REFERENCES core.connections (id) ON DELETE SET NULL,
  ADD COLUMN committed_ticket bigint NOT NULL DEFAULT 0;

UPDATE core.session_connections
SET committed_connection_id = connection_id,
    committed_ticket = written_ticket
WHERE written_by_request IS NULL;

ALTER TABLE core.sessions
  ADD COLUMN written_by_request uuid,
  ADD COLUMN written_ticket bigint NOT NULL DEFAULT 0,
  ADD COLUMN revision bigint NOT NULL DEFAULT 0,
  ADD COLUMN committed_model text,
  ADD COLUMN committed_effort text,
  ADD COLUMN committed_task text,
  ADD COLUMN committed_connection_id uuid REFERENCES core.connections (id) ON DELETE SET NULL,
  ADD COLUMN committed_ticket bigint NOT NULL DEFAULT 0;

UPDATE core.sessions
SET committed_model = model,
    committed_effort = effort,
    committed_task = task,
    committed_connection_id = connection_id;

-- core.reserve keeps the money hold, attempt and task log atomic. Auto model/effort/task
-- pins are written by the ledger only when the request owns the conversation's pending
-- connection write (or the workspace has no stored connections), so a stale reserve cannot
-- leave its pin behind.
CREATE OR REPLACE FUNCTION core.reserve(
  p_request_id uuid,
  p_attempt_id uuid,
  p_workspace text,
  p_model text,
  p_hold_nanos bigint,
  p_body_hash bytea,
  p_key text,
  p_api text,
  p_requested text,
  p_decision jsonb,
  p_api_key uuid,
  p_session_key bytea,
  p_session_model text,
  p_session_effort text,
  p_session_task text,
  p_has_work boolean,
  p_work_current uuid,
  p_work_starts boolean,
  p_work_kind text,
  p_work_started_as text,
  p_work_sure real,
  p_work_said boolean,
  p_work_signs text[],
  p_work_turns integer,
  p_lease_seconds double precision
) RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE
  v_claimed uuid;
  v_status text;
  v_concurrent integer;
  v_within_cap boolean;
  v_within_limit boolean := true;
  v_running bigint;
  v_task uuid;
  v_conversation uuid;
BEGIN
  INSERT INTO core.requests
    (id, workspace_id, idempotency_key, body_hash, requested_model, state, api, decision,
     api_key_id)
  VALUES
    (p_request_id, p_workspace, p_key, p_body_hash, p_requested, 'running', p_api,
     p_decision, p_api_key)
  ON CONFLICT (workspace_id, idempotency_key) DO NOTHING
  RETURNING id INTO v_claimed;
  IF v_claimed IS NULL THEN
    RETURN false;
  END IF;

  UPDATE core.workspaces
    SET held_nanos = held_nanos + p_hold_nanos
    WHERE id = p_workspace
    RETURNING status, concurrent_requests, held_nanos + spent_nanos <= cap_nanos
      INTO v_status, v_concurrent, v_within_cap;
  IF NOT FOUND OR v_status <> 'active' THEN
    RAISE EXCEPTION 'workspace suspended' USING ERRCODE = 'HD001';
  END IF;

  IF p_api_key IS NOT NULL THEN
    UPDATE core.api_keys
      SET held_nanos = held_nanos + p_hold_nanos,
          spent_nanos = CASE WHEN period_start < core.period_start(limit_period)
            THEN 0 ELSE spent_nanos END,
          period_start = greatest(period_start, core.period_start(limit_period))
      WHERE id = p_api_key AND revoked_at IS NULL AND paused_at IS NULL
        AND (expires_at IS NULL OR expires_at > now())
      RETURNING coalesce(held_nanos + spent_nanos <= limit_nanos, true)
        INTO v_within_limit;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'api key revoked' USING ERRCODE = 'HD002';
    END IF;
  END IF;
  IF NOT v_within_cap THEN
    RAISE EXCEPTION 'over cap' USING ERRCODE = 'HD003';
  END IF;
  IF NOT v_within_limit THEN
    RAISE EXCEPTION 'over key limit' USING ERRCODE = 'HD004';
  END IF;

  SELECT count(*) INTO v_running
    FROM core.attempts WHERE workspace_id = p_workspace AND state = 'held';
  IF v_running >= v_concurrent THEN
    RAISE EXCEPTION 'too many running' USING ERRCODE = 'HD005';
  END IF;

  INSERT INTO core.attempts
    (id, request_id, workspace_id, model, state, held_nanos, lease_expires_at, api_key_id)
  VALUES
    (p_attempt_id, p_request_id, p_workspace, p_model, 'held', p_hold_nanos,
     now() + make_interval(secs => p_lease_seconds), p_api_key);

  IF p_session_key IS NOT NULL AND p_has_work THEN
    IF p_work_signs IS NOT NULL THEN
      UPDATE core.requests
        SET signs = ARRAY(
          SELECT DISTINCT unnest(coalesce(signs, '{}') || p_work_signs) ORDER BY 1)
        WHERE id = (
          SELECT id FROM core.requests WHERE task_id = p_work_current
            AND id <> p_request_id ORDER BY created_at DESC LIMIT 1)
          AND state = 'succeeded'
          AND (decision->'features'->>'assistant_turns')::int < p_work_turns;
    END IF;
    v_task := NULL;
    IF NOT p_work_starts THEN
      UPDATE core.tasks
        SET messages = messages + p_work_said::int,
            kind = coalesce(kind, p_work_kind),
            sure = coalesce(sure, p_work_sure),
            last_used_at = now()
        WHERE id = p_work_current AND workspace_id = p_workspace
        RETURNING id INTO v_task;
    END IF;
    IF v_task IS NULL THEN
      v_task := gen_random_uuid();
      SELECT conversation INTO v_conversation
        FROM core.tasks WHERE id = p_work_current AND workspace_id = p_workspace;
      v_conversation := coalesce(v_conversation, gen_random_uuid());
      INSERT INTO core.tasks
        (id, workspace_id, conversation, number, kind, started_as, sure, messages)
      SELECT v_task, p_workspace, v_conversation,
          1 + coalesce(max(number), 0), p_work_kind, p_work_started_as, p_work_sure,
          p_work_said::int
        FROM core.tasks WHERE conversation = v_conversation;
    END IF;
    UPDATE core.requests SET task_id = v_task WHERE id = p_request_id;
  END IF;
  RETURN true;
END;
$$;
