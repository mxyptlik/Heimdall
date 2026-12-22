-- Invitations send email, so each workspace may send only so many a day.
ALTER TABLE core.workspaces
  ADD COLUMN invite_day date NOT NULL DEFAULT '-infinity',
  ADD COLUMN invites_sent integer NOT NULL DEFAULT 0;
