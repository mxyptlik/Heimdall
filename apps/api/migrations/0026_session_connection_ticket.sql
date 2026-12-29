-- Order concurrent sticky-connection claims so an older request never overwrites a newer
-- request's connection, while any successful request can still commit its serving connection.
CREATE SEQUENCE core.session_connection_ticket;
ALTER TABLE core.session_connections
  ADD COLUMN written_ticket bigint NOT NULL DEFAULT 0;
