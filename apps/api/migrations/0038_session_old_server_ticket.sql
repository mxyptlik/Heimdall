-- A server of the previous version moves a conversation's connection on the opening's row only,
-- so a newer server must notice that and stop using the older note it keeps beside that row.
-- noted_ticket is committed_ticket as this version last left it; old_ticket is the highest
-- ticket found there that it had not left. Older servers ignore both.

ALTER TABLE core.session_connections
  ADD COLUMN noted_ticket bigint,
  ADD COLUMN old_ticket bigint;

-- What is already there counts as noted, so the notes kept before the upgrade stay usable.
UPDATE core.session_connections SET noted_ticket = committed_ticket;
