-- Models a workspace has turned off on one connection, by canonical card model id.
-- Additive only: kept on the connection itself, so removing the connection removes the setting.
ALTER TABLE core.connections ADD COLUMN models_off text[] NOT NULL DEFAULT '{}';
