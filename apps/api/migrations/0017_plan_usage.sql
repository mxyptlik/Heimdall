-- Plan usage and renewal state for each connected provider account.
-- One row per connection, replaced by each new reading or limit observation.
CREATE TABLE core.plan_usage (
  connection_id uuid PRIMARY KEY REFERENCES core.connections (id) ON DELETE CASCADE,
  provider      text NOT NULL CHECK (provider <> ''),
  state         text NOT NULL DEFAULT 'ok'
    CHECK (state IN ('ok', 'limited', 'exhausted', 'unknown')),
  limit_reached boolean NOT NULL DEFAULT false,
  observed_at   timestamptz,
  -- Null when the renewal time is unknown. A limit whose renewal is unknown is never guessed.
  renews_at     timestamptz,
  -- When to try again while the renewal time is unknown (growing waits up to a cap).
  next_check_at timestamptz,
  attempts      integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  plan          text,
  source        text NOT NULL DEFAULT 'unknown',
  -- The plan windows read from the provider, in the shape plan_usage.py describes.
  windows       jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(windows) = 'array'),
  error         text,
  detail        text,
  code          text,
  kind          text,
  updated_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX plan_usage_renewal ON core.plan_usage (renews_at) WHERE renews_at IS NOT NULL;
CREATE INDEX plan_usage_next_check ON core.plan_usage (next_check_at)
  WHERE next_check_at IS NOT NULL;
