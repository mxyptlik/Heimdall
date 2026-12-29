-- The provider connection each conversation is using, for auto and named requests.
-- Kept apart from core.sessions so a named-model request can share it without writing
-- an auto model pin. Nullable so deleting a connection clears only this preference.
CREATE TABLE core.session_connections (
  workspace_id        text NOT NULL REFERENCES core.workspaces (id),
  key                  bytea NOT NULL,
  connection_id        uuid REFERENCES core.connections (id) ON DELETE SET NULL,
  written_by_request  uuid,
  revision             bigint NOT NULL DEFAULT 0,
  updated_at           timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (workspace_id, key)
);

INSERT INTO core.session_connections (workspace_id, key, connection_id)
SELECT workspace_id, key, connection_id
FROM core.sessions
WHERE connection_id IS NOT NULL
ON CONFLICT (workspace_id, key) DO NOTHING;
