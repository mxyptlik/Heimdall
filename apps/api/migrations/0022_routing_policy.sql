-- Workspace model pin and connection policy, and per-key connection narrowing.
ALTER TABLE core.preferences
  ADD COLUMN pinned_model text,
  ADD COLUMN connection_mode text NOT NULL DEFAULT 'any'
    CHECK (connection_mode IN ('any', 'prefer', 'only')),
  ADD COLUMN connection_targets jsonb NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE core.api_keys
  ADD COLUMN connection_targets jsonb NOT NULL DEFAULT '[]'::jsonb;

-- admit_key also returns the key's connection targets, so the request path stays one trip.
DROP FUNCTION IF EXISTS core.admit_key(bytea);

CREATE FUNCTION core.admit_key(p_digest bytea) RETURNS TABLE (
  id uuid,
  workspace_id text,
  access text,
  models text[],
  requests_per_minute integer,
  status text,
  paused boolean,
  admitted boolean,
  wait integer,
  connection_targets jsonb
) LANGUAGE plpgsql AS $$
DECLARE
  v_key_id uuid;
  v_workspace_id text;
  v_status text;
  v_workspace_limit integer;
  v_workspace_start timestamptz;
  v_workspace_requests integer;
  v_access text;
  v_models text[];
  v_key_limit integer;
  v_key_start timestamptz;
  v_key_requests integer;
  v_paused boolean;
  v_last_used timestamptz;
  v_connection_targets jsonb;
  v_minute timestamptz := date_trunc('minute', now());
  v_admitted boolean := false;
BEGIN
  -- Find the key, including an old digest that is still in its grace period.
  SELECT k.id, k.workspace_id INTO v_key_id, v_workspace_id
  FROM core.api_keys k
  WHERE (k.digest = p_digest OR (k.old_digest = p_digest AND k.old_until > now()))
    AND k.revoked_at IS NULL
    AND (k.expires_at IS NULL OR k.expires_at > now());
  IF NOT FOUND THEN
    RETURN;
  END IF;

  -- The workspace's row is always locked before the key's.
  SELECT w.status, w.requests_per_minute, w.minute_start, w.minute_requests
  INTO v_status, v_workspace_limit, v_workspace_start, v_workspace_requests
  FROM core.workspaces w
  WHERE w.id = v_workspace_id
  FOR NO KEY UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;

  -- Lock and read the key again, with the same conditions, in case it changed meanwhile.
  SELECT k.access, k.models, k.requests_per_minute, k.minute_start, k.minute_requests,
         k.paused_at IS NOT NULL, k.last_used_at, k.connection_targets
  INTO v_access, v_models, v_key_limit, v_key_start, v_key_requests, v_paused, v_last_used,
       v_connection_targets
  FROM core.api_keys k
  WHERE k.workspace_id = v_workspace_id AND k.id = v_key_id
    AND (k.digest = p_digest OR (k.old_digest = p_digest AND k.old_until > now()))
    AND k.revoked_at IS NULL
    AND (k.expires_at IS NULL OR k.expires_at > now())
  FOR NO KEY UPDATE;
  IF NOT FOUND THEN
    RETURN;
  END IF;

  -- A suspended workspace, a paused key or a read-only key is not counted.
  IF v_status = 'active' AND NOT v_paused AND v_access <> 'read' THEN
    -- Check both limits before changing either count.
    IF (v_workspace_start < v_minute OR v_workspace_requests < v_workspace_limit)
       AND (v_key_limit IS NULL OR v_key_start < v_minute OR v_key_requests < v_key_limit) THEN
      v_admitted := true;
      UPDATE core.workspaces w SET
        minute_requests = CASE WHEN w.minute_start < v_minute
          THEN 1 ELSE w.minute_requests + 1 END,
        minute_start = greatest(w.minute_start, v_minute)
      WHERE w.id = v_workspace_id;
      IF v_key_limit IS NOT NULL THEN
        UPDATE core.api_keys k SET
          minute_requests = CASE WHEN k.minute_start < v_minute
            THEN 1 ELSE k.minute_requests + 1 END,
          minute_start = greatest(k.minute_start, v_minute)
        WHERE k.id = v_key_id;
      END IF;
    END IF;
  END IF;

  -- Last use is written at most once a minute.
  IF v_status = 'active' AND NOT v_paused
     AND (v_last_used IS NULL OR v_last_used < now() - interval '1 minute') THEN
    UPDATE core.api_keys k SET last_used_at = now() WHERE k.id = v_key_id;
  END IF;

  RETURN QUERY
    SELECT v_key_id, v_workspace_id, v_access, v_models, v_key_limit,
      v_status, v_paused, v_admitted,
      60 - floor(extract(second FROM now()))::int,
      v_connection_targets;
END;
$$;
