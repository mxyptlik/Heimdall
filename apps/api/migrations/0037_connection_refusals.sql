-- Models a provider refused as unavailable to one connection's key, and when each is tried again,
-- so a restart keeps them and every server sees them. Additive only; older servers ignore it.
CREATE TABLE core.connection_refusals (
  connection_id uuid NOT NULL REFERENCES core.connections (id) ON DELETE CASCADE,
  model         text NOT NULL,  -- canonical card model id
  until         timestamptz NOT NULL,
  PRIMARY KEY (connection_id, model)
);
