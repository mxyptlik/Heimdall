-- One ledger for the Python gateway. Amounts are whole nano-dollars (1 USD = 1e9).
CREATE TABLE core.workspaces (
  id          text PRIMARY KEY,
  cap_nanos   bigint NOT NULL CHECK (cap_nanos >= 0),
  -- Worst-case cost of calls still running.
  held_nanos  bigint NOT NULL DEFAULT 0 CHECK (held_nanos >= 0),
  -- Settled cost, plus the full hold of any call whose real cost is unknown.
  spent_nanos bigint NOT NULL DEFAULT 0 CHECK (spent_nanos >= 0),
  created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE core.requests (
  id              uuid PRIMARY KEY,
  workspace_id    text NOT NULL REFERENCES core.workspaces (id),
  -- Cleared when a call certainly cost nothing, so the caller may retry.
  idempotency_key text,
  body_hash       bytea NOT NULL,
  requested_model text NOT NULL,
  state           text NOT NULL CHECK (state IN ('running', 'succeeded', 'failed', 'unknown')),
  error_code      text,
  -- Kept only for keyed requests, and only until response_expires_at.
  response        bytea,
  response_expires_at timestamptz,
  created_at      timestamptz NOT NULL DEFAULT now(),
  finished_at     timestamptz,
  UNIQUE (workspace_id, idempotency_key)
);
CREATE INDEX requests_response_expiry ON core.requests (response_expires_at)
  WHERE response IS NOT NULL;

CREATE TABLE core.attempts (
  id                  uuid PRIMARY KEY,
  request_id          uuid NOT NULL REFERENCES core.requests (id),
  workspace_id        text NOT NULL REFERENCES core.workspaces (id),
  model               text NOT NULL,
  state               text NOT NULL CHECK (state IN ('held', 'settled', 'released', 'unknown')),
  held_nanos          bigint NOT NULL CHECK (held_nanos >= 0),
  cost_nanos          bigint CHECK (cost_nanos >= 0),
  served_model        text,
  provider_request_id text,
  input_tokens        bigint,
  output_tokens       bigint,
  lease_expires_at    timestamptz NOT NULL,
  created_at          timestamptz NOT NULL DEFAULT now(),
  finished_at         timestamptz
);
CREATE INDEX attempts_request ON core.attempts (request_id);
CREATE INDEX attempts_lease ON core.attempts (lease_expires_at) WHERE state = 'held';
