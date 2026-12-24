-- What the traffic showed about how a request went: names from signs.py, never any text.
-- Null until something followed it, because then nobody can tell.
ALTER TABLE core.requests ADD COLUMN signs text[];
