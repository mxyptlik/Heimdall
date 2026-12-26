-- One row for each model of a connection's own list, derived when the list is read, so that
-- listing needs no Offer to be built. Additive only: `offers` is still written for older servers.
CREATE TABLE core.connection_models (
  connection_id uuid NOT NULL REFERENCES core.connections (id) ON DELETE CASCADE,
  offer_id      text NOT NULL,
  names         text[] NOT NULL,  -- every card name the offer could be matched to
  card_name     text,             -- the name of its own new card, if it may have one
  card          jsonb,            -- the facts of this offer as a card; NULL when unusable
  offer         jsonb NOT NULL,   -- the filled Offer, built only for a named or pinned model
  PRIMARY KEY (connection_id, offer_id)
);
CREATE INDEX connection_models_names ON core.connection_models USING gin (names);

-- The `last_success` the rows were derived from. An older server leaves it behind.
ALTER TABLE core.connection_model_lists ADD COLUMN derived_from timestamptz;
