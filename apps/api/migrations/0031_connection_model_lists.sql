-- The model list each connected provider account returns for its own key. Additive only.
-- One row per connection, removed with it. No list is ever shared between connections.
CREATE TABLE core.connection_model_lists (
  connection_id uuid PRIMARY KEY REFERENCES core.connections (id) ON DELETE CASCADE,
  offers        jsonb,          -- last complete list, Offer shape; NULL until the first success
  last_success  timestamptz,
  last_try      timestamptz,
  error_code    text CHECK (error_code IN
                  ('key_refused', 'unreachable', 'bad_reply', 'too_large', 'key_unreadable')),
  failures      integer NOT NULL DEFAULT 0 CHECK (failures >= 0),
  -- How many readings in a row were empty or lost more than half the list.
  short_streak  integer NOT NULL DEFAULT 0 CHECK (short_streak >= 0),
  next_due      timestamptz,
  lease_until   timestamptz,
  lease_token   uuid,
  CHECK ((lease_until IS NULL) = (lease_token IS NULL)),
  CHECK ((offers IS NULL) = (last_success IS NULL))
);
