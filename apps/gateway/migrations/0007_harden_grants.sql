-- 0007: least-privilege grant tightening (repair pass). Additive only.
-- Immutable and append-only records lose UPDATE; mutable workflow state
-- (leases, pointers, quota counters, revocation flags, credential rotations,
-- claim lifecycles, budget settlement, replay retention) keeps it. DELETE
-- remains revoked everywhere from the baseline migration.
REVOKE UPDATE ON access.tenants FROM heimdall_app;
REVOKE UPDATE ON access.policy_versions FROM heimdall_app;
-- catalog.candidates keeps UPDATE: staging upserts provider metadata per revision.
REVOKE UPDATE ON catalog.profile_revisions FROM heimdall_app;
REVOKE UPDATE ON catalog.evidence FROM heimdall_app;
REVOKE UPDATE ON catalog.price_schedules FROM heimdall_app;
REVOKE UPDATE ON catalog.candidates FROM heimdall_app;
REVOKE UPDATE ON routing.decision_metadata FROM heimdall_app;
REVOKE UPDATE ON routing.prepared_route_claims FROM heimdall_app;
REVOKE UPDATE ON invocation.attempts FROM heimdall_app;
REVOKE UPDATE ON invocation.usage_ledger FROM heimdall_app;
REVOKE UPDATE ON feedback.outcome_events FROM heimdall_app;
REVOKE UPDATE ON feedback.aggregate_versions FROM heimdall_app;
