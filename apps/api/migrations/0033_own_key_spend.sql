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

CREATE INDEX attempts_own_held ON core.attempts (connection_id, model)
  WHERE own_key AND state = 'held';

-- Whether each plan connection has been taking money for each model, kept as calls settle so
-- that a hold reads one row. No row, or no money_last, means open. Nothing here points at the
-- connection: a call may settle after its connection was removed.
CREATE TABLE core.plan_gates (
  workspace_id text NOT NULL REFERENCES core.workspaces (id) ON DELETE CASCADE,
  connection_id uuid NOT NULL,
  model text NOT NULL,
  -- When the latest call shown covered was started.
  covered_from timestamptz,
  -- When money was first and last seen since the plan was last shown to cover or renewed,
  -- and whether it was seen again by a call started after the first.
  money_first timestamptz,
  money_last timestamptz,
  money_again boolean NOT NULL DEFAULT false,
  -- How many calls took it since then, so a late reply can take one back.
  money_calls integer NOT NULL DEFAULT 0,
  -- When the plan was due to renew, as known at the latest money. Null if unknown.
  resets_at timestamptz,
  PRIMARY KEY (workspace_id, connection_id, model)
);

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

-- When the allowance that a plan connection has used up comes back, going by its latest usage
-- reading: the last of the used-up windows to reset, or with none shown used up the last of all.
CREATE FUNCTION core.plan_reset(p_connection uuid) RETURNS timestamptz LANGUAGE sql STABLE AS $$
  SELECT coalesce(
    max(w.at) FILTER (WHERE w.at > now() AND w.used_up),
    max(w.at) FILTER (WHERE w.at > now()),
    max(p.renews_at) FILTER (WHERE p.renews_at > now()))
  FROM core.plan_usage p
  LEFT JOIN LATERAL (
    SELECT (e->>'renews_at')::timestamptz AS at,
      coalesce((e->>'remaining')::numeric <= 0, false) OR coalesce(e->>'status' IN
        ('rate-limited', 'rate_limited', 'limited', 'exhausted', 'blocked', 'used_up',
         'used-up'), false) AS used_up
    FROM jsonb_array_elements(p.windows) e
  ) w ON true
  WHERE p.connection_id = p_connection
$$;

-- Whether an attempt took money from a plan, or may have.
CREATE FUNCTION core.plan_money(a core.attempts) RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
  SELECT (core.own_part(a)).spent > 0
    AND NOT (a.state = 'settled'
      AND coalesce(a.billing_source IN ('go', 'go-plus', 'free'), false))
$$;

-- Only a reply saying the plan covered the call opens it, whatever cost it reports: a real one
-- reports none. Only a call that took money, or may have, closes it. A free model's reply, or a
-- zero cost with no word of the plan, says nothing either way.
CREATE FUNCTION core.note_plan_gate() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  g core.plan_gates%ROWTYPE;
  v_proof boolean := NEW.state = 'settled'
    AND coalesce(NEW.billing_source IN ('go', 'go-plus'), false);
  v_money boolean := core.plan_money(NEW);
  v_was boolean := core.plan_money(OLD);
  v_at timestamptz := coalesce(NEW.finished_at, now());
BEGIN
  IF NEW.connection_id IS NULL OR NOT (v_proof OR v_money OR v_was) THEN
    RETURN NULL;
  END IF;
  -- Always locked before the gate's row.
  PERFORM 1 FROM core.workspaces WHERE id = NEW.workspace_id FOR NO KEY UPDATE;
  INSERT INTO core.plan_gates (workspace_id, connection_id, model)
    VALUES (NEW.workspace_id, NEW.connection_id, NEW.model) ON CONFLICT DO NOTHING;
  SELECT * INTO g FROM core.plan_gates WHERE workspace_id = NEW.workspace_id
    AND connection_id = NEW.connection_id AND model = NEW.model FOR UPDATE;
  IF v_proof THEN
    g.covered_from := greatest(g.covered_from, NEW.created_at);
  END IF;
  -- A call counted as money turns out to have taken none, say one that had no answer in time.
  IF v_was AND NOT v_money AND OLD.finished_at >= g.money_first THEN
    g.money_calls := g.money_calls - 1;
  END IF;
  -- A reply to a call started before the money was seen says nothing about now.
  IF (v_proof AND NEW.created_at >= g.money_last) OR g.money_calls <= 0 THEN
    g.money_first := NULL;
    g.money_last := NULL;
    g.money_again := false;
    g.money_calls := 0;
    g.resets_at := NULL;
  END IF;
  -- Money newly seen, unless a covered call started after it has already answered.
  IF v_money AND NOT v_was AND NOT coalesce(g.covered_from > v_at, false) THEN
    IF g.money_last IS NULL OR coalesce(g.resets_at <= now(), false) THEN
      g.money_first := v_at;
      g.money_last := v_at;
      g.money_again := false;
      g.money_calls := 1;
    ELSE
      g.money_again := g.money_again OR NEW.created_at > g.money_first;
      g.money_last := greatest(g.money_last, v_at);
      g.money_calls := g.money_calls + 1;
    END IF;
    g.resets_at := core.plan_reset(NEW.connection_id);
  END IF;
  UPDATE core.plan_gates SET covered_from = g.covered_from, money_first = g.money_first,
      money_last = g.money_last, money_again = g.money_again, money_calls = g.money_calls,
      resets_at = g.resets_at
    WHERE workspace_id = NEW.workspace_id AND connection_id = NEW.connection_id
      AND model = NEW.model;
  RETURN NULL;
END;
$$;

-- After attempts_count_own, by name, which locks the workspace.
CREATE TRIGGER attempts_plan_gate
  AFTER UPDATE OF state, cost_nanos, billing_source ON core.attempts FOR EACH ROW
  WHEN (NEW.own_key AND NEW.connection_paid_by = 'plan' AND NEW.state IN ('settled', 'unknown'))
  EXECUTE FUNCTION core.note_plan_gate();

-- Whether a hold fits under the workspace's limit for its own keys. The caller has locked the
-- workspace's row.
CREATE FUNCTION core.own_within_limit(p_workspace text, p_hold bigint)
RETURNS boolean LANGUAGE sql AS $$
  SELECT own_cap_nanos IS NULL
      OR own_held_nanos + p_hold + own_spent_nanos - own_covered_nanos <= own_cap_nanos
    FROM core.workspaces WHERE id = p_workspace
$$;

-- Whether a call through a plan connection is made whatever the money limits say. The caller
-- has locked the workspace's row, so no other hold appears while this looks.
--
-- A plan is open for a model, for any number of calls, while nothing says it takes money: no
-- money was seen, or a covered call started after it, or the plan has renewed since. Otherwise
-- only one call at a time may try it, to notice that it covers again: the first at once, and
-- after that no sooner than 15 minutes after the last money seen, or than money has already
-- been seen for, whichever is longer.
CREATE FUNCTION core.plan_unchecked(p_workspace text, p_plan uuid, p_model text)
RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE
  g core.plan_gates%ROWTYPE;
BEGIN
  SELECT * INTO g FROM core.plan_gates
    WHERE workspace_id = p_workspace AND connection_id = p_plan AND model = p_model;
  IF g.money_last IS NULL OR coalesce(g.resets_at <= now(), false) THEN
    RETURN true;
  END IF;
  IF EXISTS (SELECT 1 FROM core.attempts a WHERE a.own_key AND a.state = 'held'
      AND a.connection_id = p_plan AND a.model = p_model AND a.workspace_id = p_workspace) THEN
    RETURN false;
  END IF;
  RETURN NOT g.money_again
    OR now() >= g.money_last + greatest(interval '15 minutes', g.money_last - g.money_first);
END;
$$;

-- core.reserve, as in 0027 with the same signature. The operator's cap now leaves out what
-- own keys paid, and a call the server marked as the workspace's own is checked against the
-- workspace's limit instead. A call through a plan that takes no money passes all of them. With no such mark and no own_* money it behaves as before.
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
  -- own key: 'use', or 'plan:<connection id>'. An older server never sets it.
  v_payer text := coalesce(current_setting('heimdall.own_key', true), '');
  v_plan uuid;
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
  v_plan := nullif(substring(v_payer FROM '^plan:(.*)$'), '')::uuid;
  -- An open plan, or the one call that tries it again, passes every money limit.
  IF v_plan IS NULL OR NOT core.plan_unchecked(p_workspace, v_plan, p_model) THEN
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
