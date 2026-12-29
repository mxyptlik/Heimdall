-- Hold and settle a call in one database trip each. A refusal raises its own SQLSTATE so
-- that everything the function changed is rolled back.

-- SQLSTATEs: HD001 suspended, HD002 key revoked, HD003 over cap, HD004 over key limit,
-- HD005 too many running, HD006 unknown attempt.
CREATE FUNCTION core.reserve(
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

  -- Each refusal rolls everything back, so the idempotency key stays usable. The row stays
  -- locked from here, so two calls cannot both take the last slot.
  UPDATE core.workspaces
    SET held_nanos = held_nanos + p_hold_nanos
    WHERE id = p_workspace
    RETURNING status, concurrent_requests, held_nanos + spent_nanos <= cap_nanos
      INTO v_status, v_concurrent, v_within_cap;
  IF NOT FOUND OR v_status <> 'active' THEN
    RAISE EXCEPTION 'workspace suspended' USING ERRCODE = 'HD001';
  END IF;

  -- Revoking a key locks the same row, so it is either seen here or comes after this call.
  IF p_api_key IS NOT NULL THEN
    -- A new period starts from nothing spent. Nothing goes back to an earlier period.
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

  IF p_session_key IS NOT NULL THEN
    INSERT INTO core.sessions (workspace_id, key, model, effort, task)
    VALUES (p_workspace, p_session_key, p_session_model, p_session_effort, p_session_task)
    ON CONFLICT (workspace_id, key) DO UPDATE
      SET model = excluded.model, effort = excluded.effort,
          task = coalesce(excluded.task, core.sessions.task), used_at = now();

    -- Add the request to its task, or start one. The hold has locked the workspace's row, so
    -- two requests cannot take the same number.
    IF p_has_work THEN
      IF p_work_signs IS NOT NULL THEN
        -- Only for an answer this request goes on from. When the caller sends the same
        -- request again, nothing has followed the answer yet.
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
      UPDATE core.sessions SET task_id = v_task
        WHERE workspace_id = p_workspace AND key = p_session_key;
    END IF;
  END IF;
  RETURN true;
END;
$$;

CREATE FUNCTION core.settle(
  p_attempt_id uuid,
  p_request_id uuid,
  p_unknown boolean,
  p_cost_nanos bigint,
  p_served_model text,
  p_input_tokens bigint,
  p_output_tokens bigint,
  p_cache_read_tokens bigint,
  p_cache_write_tokens bigint,
  p_state text,
  p_error_code text,
  p_response bytea,
  p_signs text[],
  p_ttl_hours integer
) RETURNS void LANGUAGE plpgsql AS $$
DECLARE
  v_attempt core.attempts%ROWTYPE;
  v_settle boolean := false;
  v_mark_unknown boolean := false;
  v_cost bigint;
  v_was_held boolean;
  v_counted bigint;
  v_freed bigint;
  v_moved bigint;
  v_since timestamptz;
BEGIN
  -- Locked in the same order as everywhere else: attempt, then workspace, then key.
  SELECT * INTO v_attempt FROM core.attempts WHERE id = p_attempt_id FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'unknown attempt' USING ERRCODE = 'HD006';
  END IF;

  IF p_unknown THEN
    IF v_attempt.state NOT IN ('held', 'unknown') THEN
      RETURN;
    END IF;
    IF v_attempt.state = 'held' THEN
      v_cost := v_attempt.held_nanos;
      v_mark_unknown := true;
    END IF;
  ELSE
    IF v_attempt.state NOT IN ('held', 'unknown')
       AND NOT (v_attempt.state = 'settled' AND v_attempt.cost_source = 'lookup') THEN
      RETURN;
    END IF;
    v_cost := p_cost_nanos;
    v_settle := true;
  END IF;

  IF v_settle OR v_mark_unknown THEN
    v_was_held := v_attempt.state = 'held';
    -- What it counts as spent so far: its real cost if known, or else its whole hold.
    v_counted := CASE WHEN v_attempt.state = 'settled'
      THEN v_attempt.cost_nanos ELSE v_attempt.held_nanos END;
    v_freed := CASE WHEN v_was_held THEN v_attempt.held_nanos ELSE 0 END;
    v_moved := CASE WHEN v_was_held
      THEN v_cost ELSE v_cost - v_counted END;
    v_since := CASE WHEN v_was_held THEN NULL ELSE v_attempt.finished_at END;

    UPDATE core.workspaces
      SET held_nanos = held_nanos - v_freed,
          spent_nanos = spent_nanos + v_moved
      WHERE id = v_attempt.workspace_id;

    IF v_attempt.api_key_id IS NOT NULL THEN
      -- A cost counts in the period its call ended in, so a late correction of an earlier
      -- period changes nothing here. The workspace's row is locked first everywhere.
      UPDATE core.api_keys
        SET held_nanos = held_nanos - v_freed,
            spent_nanos = greatest(0,
              CASE WHEN period_start < core.period_start(limit_period)
                THEN 0 ELSE spent_nanos END
              + CASE WHEN v_since IS NULL
                  OR v_since >= greatest(period_start, core.period_start(limit_period))
                THEN v_moved ELSE 0 END),
            period_start = greatest(period_start, core.period_start(limit_period))
        WHERE id = v_attempt.api_key_id;
    END IF;
  END IF;

  IF v_settle THEN
    UPDATE core.attempts
      SET state = 'settled', cost_nanos = p_cost_nanos, cost_source = 'response',
          served_model = coalesce(p_served_model, served_model),
          input_tokens = p_input_tokens, output_tokens = p_output_tokens,
          cache_read_tokens = p_cache_read_tokens,
          cache_write_tokens = p_cache_write_tokens,
          finished_at = coalesce(finished_at, now())
      WHERE id = v_attempt.id;
  ELSIF v_mark_unknown THEN
    UPDATE core.attempts
      SET state = 'unknown', finished_at = now(),
          next_lookup_at = now() + interval '2 seconds'
      WHERE id = v_attempt.id;
  END IF;

  UPDATE core.requests
    SET state = p_state, error_code = p_error_code, finished_at = now(),
        response = CASE WHEN idempotency_key IS NULL THEN NULL ELSE p_response END,
        response_expires_at = now() + make_interval(hours => p_ttl_hours),
        signs = nullif(p_signs, '{}')
    WHERE id = p_request_id;
END;
$$;
