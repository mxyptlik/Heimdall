-- Calls paid with a workspace's own provider key get their own running total and optional
-- limit. Only adds columns and functions; no existing row is rewritten.
--
-- held_nanos and spent_nanos stay what they always were: all money, whoever pays. The own_*
-- columns are the part of them paid with the workspace's key, so the operator's part is the
-- difference. A trigger on core.attempts keeps the own_* columns, so a server that knows
-- nothing about them (during a rolling update) cannot put them out of step.
--
-- own_covered_nanos is the part of own_spent_nanos that a flat-fee plan is proven to have
-- covered. It costs no money, so the own limit leaves it out.

-- Running servers lock these two in both orders (a settle takes the attempt first, a reserve
-- the workspace), so no fixed order is safe. Never wait long while holding one: give up well
-- before PostgreSQL would call it a deadlock and pick a server's call to kill, and try again.
DO $$
DECLARE
  v_before text := current_setting('lock_timeout');
BEGIN
  FOR i IN 1..20 LOOP
    BEGIN
      PERFORM set_config('lock_timeout', '150ms', true);
      LOCK TABLE core.attempts IN ACCESS EXCLUSIVE MODE;
      LOCK TABLE core.workspaces IN ACCESS EXCLUSIVE MODE;
      PERFORM set_config('lock_timeout', v_before, true);
      RETURN;
    EXCEPTION WHEN lock_not_available THEN
      PERFORM pg_sleep(0.05);  -- Leaving the block has given up whatever was locked.
    END;
  END LOOP;
  RAISE EXCEPTION 'the ledger tables stayed busy; start the server again';
END;
$$;

ALTER TABLE core.workspaces
  ADD COLUMN own_cap_nanos bigint CHECK (own_cap_nanos >= 0),
  ADD COLUMN own_held_nanos bigint NOT NULL DEFAULT 0 CHECK (own_held_nanos >= 0),
  ADD COLUMN own_spent_nanos bigint NOT NULL DEFAULT 0 CHECK (own_spent_nanos >= 0),
  ADD COLUMN own_covered_nanos bigint NOT NULL DEFAULT 0 CHECK (own_covered_nanos >= 0);

ALTER TABLE core.attempts
  ADD COLUMN own_key boolean NOT NULL DEFAULT false,
  ADD COLUMN billing_source text;

-- What flat-fee plans covered of an API key's calls, by the day each ended. It cost no money,
-- so the key's limit leaves it out. spent_nanos still holds it, whichever server writes it.
CREATE TABLE core.key_covered (
  api_key_id uuid NOT NULL REFERENCES core.api_keys (id) ON DELETE CASCADE,
  day date NOT NULL,
  nanos bigint NOT NULL,
  PRIMARY KEY (api_key_id, day)
);

-- What was covered in the key's current period, or ever for a limit that never starts again.
CREATE FUNCTION core.covered_of_key(p_key uuid) RETURNS bigint LANGUAGE sql STABLE AS $$
  SELECT coalesce(sum(c.nanos), 0)::bigint
  FROM core.api_keys k JOIN core.key_covered c ON c.api_key_id = k.id
  WHERE k.id = p_key
    AND c.day >= (core.period_start(k.limit_period) AT TIME ZONE 'UTC')::date
$$;

-- What one attempt adds to its workspace's own_held, own_spent and own_covered.
CREATE FUNCTION core.own_part(a core.attempts, OUT held bigint, OUT spent bigint,
  OUT covered bigint) LANGUAGE sql IMMUTABLE AS $$
  SELECT
    CASE WHEN a.state = 'held' THEN a.held_nanos ELSE 0 END,
    CASE a.state WHEN 'settled' THEN coalesce(a.cost_nanos, 0)
      WHEN 'unknown' THEN a.held_nanos ELSE 0 END,
    -- Covered only if the provider said so. Anything unclear counts as money.
    CASE WHEN a.state = 'settled' AND a.connection_paid_by = 'plan'
        AND a.billing_source IN ('go', 'go-plus', 'free')
      THEN coalesce(a.cost_nanos, 0) ELSE 0 END
$$;

CREATE FUNCTION core.count_own() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  v_new record;
  v_held bigint;
  v_spent bigint;
  v_covered bigint;
BEGIN
  v_new := core.own_part(NEW);
  v_held := v_new.held;
  v_spent := v_new.spent;
  v_covered := v_new.covered;
  IF TG_OP = 'UPDATE' THEN
    SELECT v_held - o.held, v_spent - o.spent, v_covered - o.covered
      INTO v_held, v_spent, v_covered FROM core.own_part(OLD) o;
  END IF;
  IF v_held <> 0 OR v_spent <> 0 OR v_covered <> 0 THEN
    UPDATE core.workspaces
      SET own_held_nanos = own_held_nanos + v_held,
          own_spent_nanos = own_spent_nanos + v_spent,
          own_covered_nanos = own_covered_nanos + v_covered
      WHERE id = NEW.workspace_id;
  END IF;
  IF v_covered <> 0 AND NEW.api_key_id IS NOT NULL THEN
    INSERT INTO core.key_covered AS c (api_key_id, day, nanos)
      VALUES (NEW.api_key_id,
        (coalesce(NEW.finished_at, now()) AT TIME ZONE 'UTC')::date, v_covered)
      ON CONFLICT (api_key_id, day) DO UPDATE SET nanos = c.nanos + excluded.nanos;
  END IF;
  RETURN NULL;
END;
$$;

CREATE TRIGGER attempts_count_own
  AFTER INSERT OR UPDATE OF state, held_nanos, cost_nanos, billing_source, connection_paid_by
  ON core.attempts FOR EACH ROW WHEN (NEW.own_key) EXECUTE FUNCTION core.count_own();

-- Whether a hold fits under the workspace's limit for its own keys. The caller has locked the
-- workspace's row.
CREATE FUNCTION core.own_within_limit(p_workspace text, p_hold bigint)
RETURNS boolean LANGUAGE sql AS $$
  SELECT own_cap_nanos IS NULL
      OR own_held_nanos + p_hold + own_spent_nanos - own_covered_nanos <= own_cap_nanos
    FROM core.workspaces WHERE id = p_workspace
$$;

-- core.reserve, as in 0027 with the same signature. The operator's cap now leaves out what
-- own keys paid, and a call the server marked as the workspace's own is checked against the
-- workspace's limit instead. A call through a plan connection is never refused for money,
-- whatever the plan bills. With no such mark and no own_* money it behaves as before.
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
  -- Set for one transaction by a server that counts this call as paid with the workspace's
  -- own key: 'use' or 'plan'. An older server never sets it.
  v_payer text := coalesce(current_setting('heimdall.own_key', true), '');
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
    RETURNING status, concurrent_requests,
      (held_nanos - own_held_nanos) + (spent_nanos - own_spent_nanos) <= cap_nanos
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
      RETURNING coalesce(
        held_nanos + greatest(0, spent_nanos - core.covered_of_key(id)) <= limit_nanos, true)
        INTO v_within_limit;
    IF NOT FOUND THEN
      RAISE EXCEPTION 'api key revoked' USING ERRCODE = 'HD002';
    END IF;
  END IF;
  -- No money limit applies to a plan connection.
  IF v_payer <> 'plan' THEN
    IF v_payer = '' THEN
      IF NOT v_within_cap THEN
        RAISE EXCEPTION 'over cap' USING ERRCODE = 'HD003';
      END IF;
    ELSIF NOT core.own_within_limit(p_workspace, p_hold_nanos) THEN
      RAISE EXCEPTION 'over own limit' USING ERRCODE = 'HD007';
    END IF;
    IF NOT v_within_limit THEN
      RAISE EXCEPTION 'over key limit' USING ERRCODE = 'HD004';
    END IF;
  END IF;

  SELECT count(*) INTO v_running
    FROM core.attempts WHERE workspace_id = p_workspace AND state = 'held';
  IF v_running >= v_concurrent THEN
    RAISE EXCEPTION 'too many running' USING ERRCODE = 'HD005';
  END IF;

  INSERT INTO core.attempts
    (id, request_id, workspace_id, model, state, held_nanos, lease_expires_at, api_key_id,
     own_key)
  VALUES
    (p_attempt_id, p_request_id, p_workspace, p_model, 'held', p_hold_nanos,
     now() + make_interval(secs => p_lease_seconds), p_api_key, v_payer <> '');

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
