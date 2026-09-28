-- 0021: customer support tickets, messages and the durable notification
-- outbox (FE066). Additive only. Owner: support module.
--
-- A ticket belongs to a workspace (tenant) and records the account that
-- created it. Messages are either `public` (visible to the customer) or
-- `internal` (operator notes that must never leave the operator surface).
-- The outbox is a durable queue: a notification is enqueued in the same
-- transaction as the event that produced it, retried with bounded attempts,
-- and deduplicated by a unique key so a retry cannot double-send.
CREATE SCHEMA IF NOT EXISTS support;

CREATE TABLE IF NOT EXISTS support.tickets (
  id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES identity.workspaces (id),
  created_by_account_id TEXT NOT NULL REFERENCES identity.accounts (id),
  subject TEXT NOT NULL,
  category TEXT NOT NULL CHECK (
    category IN ('account', 'billing', 'inference', 'connection', 'security', 'other')
  ),
  description TEXT NOT NULL,
  -- Optional references, validated against the same workspace before storage.
  application_id TEXT,
  request_id TEXT,
  status TEXT NOT NULL DEFAULT 'open' CHECK (
    status IN ('open', 'in_progress', 'waiting_on_customer', 'resolved', 'closed')
  ),
  priority TEXT NOT NULL DEFAULT 'normal' CHECK (priority IN ('low', 'normal', 'high')),
  assignee_account_id TEXT REFERENCES identity.accounts (id),
  -- Idempotent creation: the customer may safely retry a submission.
  idempotency_key TEXT NOT NULL,
  unread_for_customer INTEGER NOT NULL DEFAULT 0 CHECK (unread_for_customer >= 0),
  unread_for_operator BOOLEAN NOT NULL DEFAULT TRUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  resolved_at TIMESTAMPTZ,
  closed_at TIMESTAMPTZ,
  UNIQUE (workspace_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS support_tickets_workspace_idx
  ON support.tickets (workspace_id, created_at DESC);
CREATE INDEX IF NOT EXISTS support_tickets_creator_idx
  ON support.tickets (created_by_account_id, created_at DESC);
CREATE INDEX IF NOT EXISTS support_tickets_queue_idx
  ON support.tickets (status, created_at DESC);
-- The operator queue: unassigned tickets first.
CREATE INDEX IF NOT EXISTS support_tickets_unassigned_idx
  ON support.tickets (created_at DESC)
  WHERE assignee_account_id IS NULL AND status <> 'closed';

CREATE TABLE IF NOT EXISTS support.messages (
  id TEXT PRIMARY KEY,
  ticket_id TEXT NOT NULL REFERENCES support.tickets (id),
  author_account_id TEXT NOT NULL REFERENCES identity.accounts (id),
  author_kind TEXT NOT NULL CHECK (author_kind IN ('customer', 'operator')),
  visibility TEXT NOT NULL CHECK (visibility IN ('public', 'internal')),
  body TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS support_messages_ticket_idx
  ON support.messages (ticket_id, created_at ASC);

-- Append-only history: status transitions, assignment, visibility-safe audit.
CREATE TABLE IF NOT EXISTS support.events (
  id TEXT PRIMARY KEY,
  ticket_id TEXT NOT NULL REFERENCES support.tickets (id),
  actor_account_id TEXT REFERENCES identity.accounts (id),
  kind TEXT NOT NULL CHECK (
    kind IN ('created', 'replied', 'note', 'assigned', 'unassigned', 'status_changed', 'reopened')
  ),
  from_value TEXT,
  to_value TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS support_events_ticket_idx
  ON support.events (ticket_id, created_at ASC);

-- Durable notification outbox. `dedupe_key` makes enqueue idempotent; the
-- worker records every attempt and stops after max_attempts, leaving the
-- failure visible to operators rather than dropping it.
CREATE TABLE IF NOT EXISTS support.notification_outbox (
  id TEXT PRIMARY KEY,
  dedupe_key TEXT NOT NULL UNIQUE,
  ticket_id TEXT NOT NULL REFERENCES support.tickets (id),
  kind TEXT NOT NULL CHECK (kind IN ('ticket_created', 'customer_replied', 'operator_replied')),
  recipient TEXT NOT NULL,
  payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (
    status IN ('pending', 'sent', 'failed', 'suppressed')
  ),
  attempts INTEGER NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  max_attempts INTEGER NOT NULL DEFAULT 5 CHECK (max_attempts >= 1),
  last_error TEXT,
  available_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  sent_at TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS support_outbox_pending_idx
  ON support.notification_outbox (status, available_at)
  WHERE status = 'pending';

GRANT SELECT, INSERT, UPDATE ON support.tickets TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON support.messages TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON support.events TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON support.notification_outbox TO heimdall_app;
-- Tickets and their history are never deleted by the runtime: retention and
-- deletion are separate, audited jobs.
REVOKE DELETE ON support.tickets FROM heimdall_app;
REVOKE DELETE ON support.messages FROM heimdall_app;
REVOKE DELETE ON support.events FROM heimdall_app;
REVOKE DELETE ON support.notification_outbox FROM heimdall_app;
