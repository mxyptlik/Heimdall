-- Costs calculated from tokens and model prices are kept distinct from provider-reported costs
-- and later lookups. The settlement function keeps its old arity through a default source.
ALTER TABLE core.attempts DROP CONSTRAINT IF EXISTS attempts_cost_source_check;
ALTER TABLE core.attempts ADD CONSTRAINT attempts_cost_source_check
  CHECK (cost_source IN ('response', 'lookup', 'calculated'));

DROP FUNCTION IF EXISTS core.settle(
  uuid, uuid, boolean, bigint, text, bigint, bigint, bigint, bigint,
  text, text, bytea, text[], integer
);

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
  p_ttl_hours integer,
  p_cost_source text DEFAULT 'response'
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
      SET state = 'settled', cost_nanos = p_cost_nanos, cost_source = p_cost_source,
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
