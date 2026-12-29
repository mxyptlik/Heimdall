-- Offers read from each provider connection, the log of what changed, and the reading state.
CREATE TABLE core.offers (
  connection   text NOT NULL CHECK (connection <> ''),
  id           text NOT NULL CHECK (id <> ''),
  -- The offer last read, in the shape offer.py's Offer describes.
  offer        jsonb NOT NULL,
  -- SHA-256 of the offer's content, without read_at.
  content_hash bytea NOT NULL CHECK (octet_length(content_hash) = 32),
  first_seen   timestamptz NOT NULL,
  last_seen    timestamptz NOT NULL,
  -- Successful readings in a row that did not include this offer.
  missed       integer NOT NULL DEFAULT 0 CHECK (missed >= 0),
  -- Null while the offer is present.
  gone_at      timestamptz,
  PRIMARY KEY (connection, id)
);
CREATE INDEX offers_present ON core.offers (connection, id) WHERE gone_at IS NULL;

-- One row for each change. For `changed`, `fields` names each dotted field with its old and new
-- value: {"limits.context": {"old": 1000, "new": 2000}}.
CREATE TABLE core.offer_changes (
  id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  at         timestamptz NOT NULL,
  connection text NOT NULL,
  offer_id   text NOT NULL,
  what       text NOT NULL CHECK (what IN ('new', 'changed', 'gone', 'back')),
  fields     jsonb NOT NULL DEFAULT '{}',
  FOREIGN KEY (connection, offer_id) REFERENCES core.offers (connection, id)
);
CREATE INDEX offer_changes_recent ON core.offer_changes (connection, at DESC, id DESC);
CREATE INDEX offer_changes_all ON core.offer_changes (at DESC, id DESC);

-- One row for each connection: how its last reading went and when the next one is due.
CREATE TABLE core.offer_readings (
  connection   text PRIMARY KEY CHECK (connection <> ''),
  last_try     timestamptz,
  last_success timestamptz,
  -- In plain words. Null after a good reading.
  last_error   text,
  offer_count  integer NOT NULL DEFAULT 0 CHECK (offer_count >= 0),
  next_due     timestamptz,
  -- Failed readings in a row, which make the next try wait longer.
  failures     integer NOT NULL DEFAULT 0 CHECK (failures >= 0),
  -- Successful readings in a row that lost more than half the offers.
  short_streak integer NOT NULL DEFAULT 0 CHECK (short_streak >= 0),
  -- Held while one process reads this connection. It ends by itself after a crash.
  lease_until  timestamptz,
  lease_token  uuid,
  last_result  jsonb,
  CHECK ((lease_until IS NULL) = (lease_token IS NULL))
);
