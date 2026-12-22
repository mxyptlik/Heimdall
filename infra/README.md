# Deployment, maintenance, and telemetry (T049)

One nonroot gateway image, a PostgreSQL compose example, migrations, health,
redacted metrics, catalog maintenance leases, graceful shutdown, and the
operational runbooks. The upstream DSH checkout and development fixtures are
excluded from the image by `.dockerignore`.

## Ports and endpoints

| Endpoint | Purpose | Notes |
| --- | --- | --- |
| `POST /v1/routes`, `/v1/invocations`, `/v1/tools/select`, `/v1/outcomes`, `/v1/models` | Gateway API | Bearer key required. |
| `GET /health/live` | Liveness | Always `live` when the process runs. |
| `GET /health/ready` | Readiness | `ready` only with an active catalog snapshot; `not_ready` carries `catalog_stale`. |
| `GET /metrics` | Prometheus text | Unauthenticated by design: bind to an internal interface or a private network. Labels carry route templates, methods, and status classes only. |
| `GET /openapi.json` | OpenAPI document | Components from the contracts package. |

Default bind: `HEIMDALL_HOST=127.0.0.1`, `PORT=8080` (the image sets
`HEIMDALL_HOST=0.0.0.0` for container use).

## Configuration

Every value is environment-driven; missing required values fail startup with
a clear list and exit code 1 (no stack trace, no silent fallback).

| Variable | Required | Default | Notes |
| --- | --- | --- | --- |
| `DATABASE_URL` | yes | — | `postgresql://…`; must be reachable before serving. |
| `HEIMDALL_JUDGE` | no | `jev` | `jev` requires `JEV_API_KEY`, `HEIMDALL_CLASSIFIER_REGIONS`, `HEIMDALL_CLASSIFIER_PROVIDERS`. `unavailable` is an explicit operator decision: routes degrade safely and the classifier is never called. |
| `JEV_API_KEY` | when judge=jev | — | Secret; inject from a secret manager. |
| `HEIMDALL_JEV_MODEL` | no | adapter pin | Overrides the pinned classifier model. |
| `HEIMDALL_CLASSIFIER_REGIONS` / `HEIMDALL_CLASSIFIER_PROVIDERS` | when judge=jev | — | Comma-separated; must match the policy's classifier egress. |
| `HEIMDALL_ALLOW_FIXTURE` | no | `false` | Development only: permits fixture catalog records. Never enable for hosted traffic. |
| `HEIMDALL_AUTO_MIGRATE` | no | `false` | Convenient for single-instance examples; multi-replica deployments run `migrate` once before rollout. |
| `HEIMDALL_HOST` / `PORT` | no | `127.0.0.1` / `8080` | Bind address and port. |
| `HEIMDALL_SHUTDOWN_GRACE_MS` | no | `15000` | Drain window; after it the shutdown is recorded as forced. |
| `HEIMDALL_CATALOG_LEASE_MS` / `HEIMDALL_CATALOG_LEASE_SCOPE` | no | `60000` / `catalog-refresh` | Maintenance lease TTL and scope. |
| `HEIMDALL_INSTANCE_ID` | no | `host:port` | Lease owner identity; set per replica. |
| `HEIMDALL_CLASSIFIER_BUDGET_MS` | no | adapter spec | Classifier time slice. |
| `HEIMDALL_RETENTION_USAGE_DAYS` / `HEIMDALL_RETENTION_FEEDBACK_DAYS` / `HEIMDALL_RETENTION_METRICS_DAYS` | no | `90` / `180` / `30` | Declared before hosted use; enforcement is the retention runbook below. |

Secrets are never logged, never written to disk, and never appear in metrics
labels; configuration errors print variable *names* only.

## First start (compose example)

```sh
test -f .env || cp .env.example .env
docker compose --env-file .env up -d postgres
docker compose --env-file .env build gateway
# Seed the example tenant, policy, and fixture catalog; prints the key once.
docker compose --env-file .env run --rm gateway node apps/gateway/dist/main.js bootstrap-example
docker compose --env-file .env up -d gateway
curl -s http://127.0.0.1:8080/health/ready
```

The gateway service loads the local `.env`; Compose replaces its host-side
`DATABASE_URL` with the internal `postgres` service URL. The host mapping is
`127.0.0.1:55432`, so native tools can use that port without displacing a
PostgreSQL service already bound to 5432. Set `HEIMDALL_JUDGE=unavailable`
for the keyless example; set it to `jev` only after providing the Jev key and
classifier egress values.

Keyless route example (route-only; no provider credentials involved):

```sh
curl -s http://127.0.0.1:8080/v1/routes \
  -H "Authorization: Bearer $HEIMDALL_EXAMPLE_API_KEY" \
  -H 'Content-Type: application/json' \
  -d '{"applicationProfile":"coding-agent","policyRef":"pol_example00001",
       "messages":[{"role":"user","content":[{"type":"text","text":"fix the login bug"}]}]}'
```

`HEIMDALL_EXAMPLE_API_KEY` is printed once by `bootstrap-example`; it is not
stored anywhere and cannot be recovered (issue a new key instead).

## Migrations

```sh
docker compose run --rm gateway node apps/gateway/dist/main.js migrate
```

Idempotent; the deployment pipeline runs it once per release before rolling
replicas. `HEIMDALL_AUTO_MIGRATE=true` is for single-instance examples only.

## Graceful shutdown

`SIGTERM`/`SIGINT` drain in-flight requests within
`HEIMDALL_SHUTDOWN_GRACE_MS`, release the catalog maintenance lease, close the
database pool, and exit 0. If the grace window elapses, the shutdown is
recorded as forced (`heimdall_shutdown_total{outcome="forced"}`) and exits 1.
Compose sets `stop_grace_period` above the drain window.

## Metrics and telemetry

`/metrics` exposes a closed catalog (`apps/gateway/src/platform/metrics.ts`):
unknown metric names, label keys, and out-of-vocabulary label values throw at
the call site, so tenant ids, prompts, keys, and model ids cannot leak by
accident. Available series include HTTP requests/durations by route template,
readiness checks, shutdown outcomes, catalog lease operations, and unresolved
catalog records. Process uptime and heap gauges are read at render time.

## Backup and restore

```sh
infra/scripts/backup.sh backups/heimdall-$(date +%Y%m%d%H%M).dump
infra/scripts/restore.sh backups/<file>.dump heimdall_restore_check
```

Restore recreates the database from a custom-format dump (catalog snapshots,
API keys, budgets, ledger rows), re-runs migrations, and expects readiness to
return `ready` before serving. Rehearse restores on a schedule; a backup that
has never been restored is not evidence.

## Rollout and rollback

1. Run `migrate` once (backward-compatible migrations only; additive changes
   ship in the release before code depends on them).
2. Roll replicas one at a time behind readiness (`/health/ready`); the catalog
   maintenance lease keeps refresh work single-owner during overlap.
3. Rollback: deploy the previous image tag (no schema rollback is required for
   additive migrations); if a release changed gate/settings artifacts, revert
   the artifact commit and redeploy — settings are versioned in git, not in
   the database.
4. Watch `heimdall_http_requests_total{status_class="5xx"}`,
   `heimdall_shutdown_total`, and `heimdall_catalog_lease_total` during and
   after the rollout.

## Retention runbook

Retention values are declared in deployment configuration (compose above) and
enforced by an operator job. Verify column names against the current schema
before scheduling; run in batches during low traffic:

```sql
-- HEIMDALL_RETENTION_USAGE_DAYS
DELETE FROM invocation.usage_ledger
 WHERE created_at < now() - INTERVAL '90 days';
-- HEIMDALL_RETENTION_FEEDBACK_DAYS
DELETE FROM feedback.outcome_events
 WHERE created_at < now() - INTERVAL '180 days';
```

Metrics retention is enforced by the scraping system
(`HEIMDALL_RETENTION_METRICS_DAYS`), not by the gateway.

## Known gaps before live invocation

- `bootstrap-example` publishes only synthetic fixture profiles and a fixture
  policy. They prove route selection but do not correspond to callable models;
  a real model catalog/profile and supported provider connection are required
  before invocation can reach a live provider.
- The `$2.00` testing ledger exists, but its reservation API is not currently
  wired around inference or Jev dispatch. Treat it as an administrative ledger,
  not as an automatic spend guard, until that integration is completed.
- The DSH connector's committed end-to-end matrix uses a stub gateway. It does
  not establish a live model call; follow its runbook and resolve the recorded
  raw-CLI tool-execution issue before relying on DSH tool calls.

- Hosted invocation provider wiring (OpenRouter credentials per provider
  family) is deployment-specific and lands with the pilot task; the compose
  example is route-only by design.
- Non-fixture catalog records stay unresolved (and counted) until the measured
  evidence pipeline feeds `resolveCandidateInputs`; no numbers are guessed.
- `/metrics` is unauthenticated: bind it to an internal interface or put it
  behind the platform's network policy.
