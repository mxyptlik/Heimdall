-- 0015: isolated demo-billing ledger (FE027). Additive only.
-- This ledger is a SANDBOX. No real payment gateway is involved, no card or bank
-- data is ever stored, and nothing here can change real budgets, entitlements or
-- enforced limits. A demo top-up credits only the demo balance.
CREATE SCHEMA IF NOT EXISTS billing;

CREATE TABLE IF NOT EXISTS billing.demo_balances (
  tenant_id TEXT PRIMARY KEY REFERENCES access.tenants (id),
  balance_minor TEXT NOT NULL DEFAULT '0',
  currency TEXT NOT NULL DEFAULT 'USD',
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS billing.demo_payments (
  id TEXT PRIMARY KEY,
  tenant_id TEXT NOT NULL REFERENCES access.tenants (id),
  kind TEXT NOT NULL CHECK (kind IN ('top-up', 'subscription', 'refund')),
  amount_minor TEXT NOT NULL,
  currency TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('succeeded', 'declined', 'pending', 'cancelled')),
  scenario TEXT NOT NULL,
  demo_only BOOLEAN NOT NULL DEFAULT TRUE,
  idempotency_key TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (tenant_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS demo_payments_tenant_idx
  ON billing.demo_payments (tenant_id, created_at DESC);

-- Demo plan visibility is illustrative only; no price is a published offer.
CREATE TABLE IF NOT EXISTS billing.demo_plans (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL,
  sort_order INTEGER NOT NULL DEFAULT 0,
  demo_only BOOLEAN NOT NULL DEFAULT TRUE
);

GRANT USAGE ON SCHEMA billing TO heimdall_app;
GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA billing TO heimdall_app;
REVOKE DELETE ON ALL TABLES IN SCHEMA billing FROM heimdall_app;
