-- Whether a workspace refuses hosts that store prompts or train on them. Its own choice, off
-- until somebody turns it on.
ALTER TABLE core.preferences ADD COLUMN no_training boolean NOT NULL DEFAULT false;
