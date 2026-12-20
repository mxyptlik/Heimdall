-- 0025: a lease on budget reservations, so a reservation that is never released cannot
-- consume a tenant's budget forever. Additive only.
--
-- Why this exists: the durable hard cap could only see SETTLED spend, because the live
-- invocation path seeded a zeroed ledger per request and never called `reserveBudget`.
-- N simultaneous requests therefore each observed the same headroom and could collectively
-- overspend. Reserving an upper bound before dispatch closes that — and introduces the
-- failure it must not have: a reservation written and never released, because the process
-- was killed or a provider call outlived every timeout, would permanently consume budget
-- and silently shrink the tenant's cap. That is a worse bug than the one being fixed.
--
-- Two mechanisms, deliberately belt-and-braces:
--   * `expires_at`, so an unreleased reservation stops counting once its lease lapses —
--     true with no process running, which is what makes it the backstop rather than the
--     sweep; and
--   * a sweep at startup that deletes lapsed rows, so the table does not accumulate them.
--
-- The default is a safety net for any row inserted without an explicit lease, including
-- the rows already present. The adapter always states the real value, so the default is
-- only ever reached if a caller forgets.
ALTER TABLE invocation.budget_reservations
  ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ NOT NULL
    DEFAULT (now() + interval '15 minutes');

-- The held-amount read filters by tenant and by lease, and that read runs on every
-- reservation under the per-tenant advisory lock.
CREATE INDEX IF NOT EXISTS budget_reservations_lease_idx
  ON invocation.budget_reservations (tenant_id, expires_at);
