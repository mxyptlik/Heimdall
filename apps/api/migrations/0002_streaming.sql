ALTER TABLE core.requests DROP CONSTRAINT requests_state_check;
ALTER TABLE core.requests ADD CONSTRAINT requests_state_check
  CHECK (state IN ('running', 'succeeded', 'failed', 'cancelled', 'unknown'));
ALTER TABLE core.requests ADD COLUMN api text NOT NULL DEFAULT 'chat';

ALTER TABLE core.attempts
  ADD COLUMN cache_read_tokens bigint,
  ADD COLUMN cache_write_tokens bigint,
  -- 'response' when the provider's reply carried the cost, 'lookup' when it was asked for later.
  ADD COLUMN cost_source text CHECK (cost_source IN ('response', 'lookup')),
  ADD COLUMN lookups integer NOT NULL DEFAULT 0,
  ADD COLUMN next_lookup_at timestamptz;
CREATE INDEX attempts_lookup ON core.attempts (next_lookup_at)
  WHERE state = 'unknown' AND provider_request_id IS NOT NULL;
