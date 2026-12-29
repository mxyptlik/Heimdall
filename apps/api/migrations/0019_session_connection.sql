-- Which provider connection a conversation is using, so an ongoing conversation prefers it.
-- Nullable so existing sessions keep working; deleting a connection clears only this preference.
ALTER TABLE core.sessions
  ADD COLUMN connection_id uuid REFERENCES core.connections (id) ON DELETE SET NULL;
