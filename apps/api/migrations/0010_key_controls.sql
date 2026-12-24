-- What each API key may do, spend and use.
ALTER TABLE core.api_keys
  -- `call` uses models and sees its own requests. `read` only looks at everyone's. `full` does both.
  ADD COLUMN access text NOT NULL DEFAULT 'full' CHECK (access IN ('call', 'read', 'full')),
  ADD COLUMN paused_at timestamptz,
  -- The only models it may use. Empty means whatever its workspace allows.
  ADD COLUMN models text[] NOT NULL DEFAULT '{}',
  -- The most it may spend in each period. Without a period the limit never starts again.
  ADD COLUMN limit_nanos bigint CHECK (limit_nanos >= 0),
  ADD COLUMN limit_period text CHECK (limit_period IN ('day', 'week', 'month')),
  ADD COLUMN held_nanos bigint NOT NULL DEFAULT 0 CHECK (held_nanos >= 0),
  -- Since period_start.
  ADD COLUMN spent_nanos bigint NOT NULL DEFAULT 0 CHECK (spent_nanos >= 0),
  ADD COLUMN period_start timestamptz NOT NULL DEFAULT '-infinity',
  ADD COLUMN requests_per_minute integer CHECK (requests_per_minute > 0),
  ADD COLUMN minute_start timestamptz NOT NULL DEFAULT '-infinity',
  ADD COLUMN minute_requests integer NOT NULL DEFAULT 0,
  -- After a key is replaced, the one before it can keep working for a while.
  ADD COLUMN old_digest bytea UNIQUE,
  ADD COLUMN old_until timestamptz;
-- Keys made before this could see everything. New ones see only their own requests.
ALTER TABLE core.api_keys ALTER COLUMN access SET DEFAULT 'call';

-- Which key asked. Empty for requests made before this was kept.
ALTER TABLE core.requests ADD COLUMN api_key_id uuid REFERENCES core.api_keys (id);
ALTER TABLE core.attempts ADD COLUMN api_key_id uuid REFERENCES core.api_keys (id);
CREATE INDEX requests_log ON core.requests (workspace_id, created_at DESC, id DESC);
CREATE INDEX attempts_key ON core.attempts (api_key_id, created_at) WHERE api_key_id IS NOT NULL;

-- When the current period began, in UTC. Weeks begin on Monday.
CREATE FUNCTION core.period_start(period text) RETURNS timestamptz LANGUAGE sql STABLE AS $$
  SELECT CASE WHEN period IS NULL THEN '-infinity' ELSE date_trunc(period, now(), 'UTC') END
$$;

-- Who changed which key, and how. Never the key itself.
CREATE TABLE core.key_events (
  id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  workspace_id text NOT NULL REFERENCES core.workspaces (id),
  key_id       uuid NOT NULL REFERENCES core.api_keys (id),
  account_id   uuid REFERENCES core.accounts (id),
  what         text NOT NULL CHECK (what IN ('created', 'changed', 'replaced', 'revoked')),
  detail       jsonb NOT NULL DEFAULT '{}',
  at           timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX key_events_workspace ON core.key_events (workspace_id, id DESC);
