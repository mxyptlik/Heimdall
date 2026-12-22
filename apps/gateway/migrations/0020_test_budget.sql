-- 0020: paid-test budget ledger (FE073). Additive only.
-- One aggregate USD cap across ALL paid test calls (provider, classifier,
-- evaluation) and retries, shared by every replica. Reservations are taken before
-- dispatch, settled after; an uncertain outcome keeps the reservation. The cap
-- cannot be raised by a top-up, a demo credit or a client field: only an operator
-- change with a recorded reason, and cumulative spend is never reset silently.
CREATE SCHEMA IF NOT EXISTS testing;

CREATE TABLE IF NOT EXISTS testing.budget (
  id TEXT PRIMARY KEY,
  currency TEXT NOT NULL DEFAULT 'USD',
  cap_minor TEXT NOT NULL,
  -- Cumulative confirmed spend in exact minor units; monotonic.
  spent_minor TEXT NOT NULL DEFAULT '0',
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO testing.budget (id, currency, cap_minor, spent_minor)
VALUES ('default', 'USD', '2.00', '0')
ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS testing.reservations (
  id TEXT PRIMARY KEY,
  category TEXT NOT NULL CHECK (category IN ('provider', 'classifier', 'evaluation')),
  amount_minor TEXT NOT NULL,
  state TEXT NOT NULL DEFAULT 'reserved' CHECK (state IN ('reserved', 'confirmed', 'uncertain', 'released')),
  owner TEXT NOT NULL,
  detail TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  settled_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS reservations_state_idx ON testing.reservations (state);

-- Append-only record of every cap/limit change with its reason and actor.
CREATE TABLE IF NOT EXISTS testing.budget_audit (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  action TEXT NOT NULL,
  old_cap_minor TEXT,
  new_cap_minor TEXT,
  reason TEXT NOT NULL,
  actor TEXT,
  recorded_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

GRANT USAGE ON SCHEMA testing TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA testing TO heimdall_app;
REVOKE DELETE ON ALL TABLES IN SCHEMA testing FROM heimdall_app;
REVOKE UPDATE ON testing.budget_audit FROM heimdall_app;
