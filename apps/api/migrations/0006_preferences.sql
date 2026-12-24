-- What each workspace chose for routing. No row means the defaults: any model, balanced.
CREATE TABLE core.preferences (
  workspace_id text PRIMARY KEY REFERENCES core.workspaces (id),
  setting      text NOT NULL DEFAULT 'balanced' CHECK (setting IN ('best', 'balanced', 'save')),
  -- The list to choose from. Models only: a company is never chosen or blocked as a whole.
  models       text[] NOT NULL DEFAULT '{}',
  -- Models never to use.
  blocked      text[] NOT NULL DEFAULT '{}',
  updated_at   timestamptz NOT NULL DEFAULT now(),
  -- Null when the operator changed it.
  updated_by   uuid REFERENCES core.accounts (id)
);
