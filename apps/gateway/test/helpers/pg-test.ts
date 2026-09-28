// Shared PostgreSQL test helper: truncating test tables serializes on an
// advisory lock so parallel hooks cannot deadlock on lock ordering.
// Identical table order everywhere is belt-and-braces underneath the lock.
// Each test FILE uses its own database (see recreateDatabase) so files never
// observe each other's rows; truncates isolate tests within a file.
import type pg from 'pg';

const TABLES = [
  'analytics.events',
  'management.closure_requests',
  'management.data_jobs',
  'management.retention_policy',
  'management.audit_events',
  'support.notification_outbox',
  'support.events',
  'support.messages',
  'support.tickets',
  'testing.reservations',
  'admission.audit',
  'admission.allowlist',
  'connections.audit',
  'connections.secrets',
  'connections.connections',
  'flags.rule_history',
  'flags.rules',
  'flags.registry',
  'tools.tool_definitions',
  'invocation.request_activity',
  'access.limits',
  'billing.demo_payments',
  'billing.demo_balances',
  'identity.applications',
  'identity.invitations',
  'identity.memberships',
  'identity.workspaces',
  'identity.sessions',
  'identity.login_states',
  'identity.email_challenges',
  'identity.password_credentials',
  'identity.external_identities',
  'identity.accounts',
  'feedback.outcome_events',
  'feedback.aggregate_versions',
  'invocation.usage_ledger',
  'invocation.budget_reservations',
  'invocation.attempts',
  'invocation.invocation_claims',
  'routing.prepared_route_claims',
  'routing.decision_metadata',
  'catalog.refresh_leases',
  'catalog.snapshots',
  'catalog.price_schedules',
  'catalog.evidence',
  'catalog.profile_revisions',
  'catalog.candidates',
  'access.quota_reservations',
  'access.credential_refs',
  'access.gateway_api_keys',
  'access.policy_versions',
  'access.tenants',
];

/** Remove all test rows. Never touches schema_migrations or roles. */
export async function truncateAll(pool: pg.Pool): Promise<void> {
  const client = await pool.connect();
  try {
    await client.query(`SELECT pg_advisory_lock(hashtext('heimdall_test_truncate'))`);
    await client.query(`TRUNCATE ${TABLES.join(', ')} RESTART IDENTITY CASCADE`);
  } finally {
    await client.query('SELECT pg_advisory_unlock(hashtext($1))', ['heimdall_test_truncate']);
    client.release();
  }
}

/** Swap the database name in a connection URL. */
export function databaseUrlFor(baseUrl: string, dbName: string): string {
  const url = new URL(baseUrl);
  url.pathname = `/${dbName}`;
  return url.toString();
}

/** Drop and recreate a disposable test database. Requires CREATEDB privilege. */
export async function recreateDatabase(adminPool: pg.Pool, dbName: string): Promise<void> {
  if (!/^[a-z_][a-z0-9_]{1,62}$/.test(dbName)) throw new Error(`refusing database name: ${dbName}`);
  await adminPool.query(`DROP DATABASE IF EXISTS "${dbName}" WITH (FORCE)`);
  await adminPool.query(`CREATE DATABASE "${dbName}"`);
}
