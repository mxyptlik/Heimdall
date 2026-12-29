-- A sign-in also ends when it has not been used for a while.
ALTER TABLE core.logins ADD COLUMN used_at timestamptz NOT NULL DEFAULT now();
