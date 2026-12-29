# Deployment and rollback runbook (FE060)

> Written for the old TypeScript gateway, removed on 2026-12-24. The website parts still hold. For the server, see [CI and releases](../ci-cd.md) and the [API guide](../../apps/api/README.md).

Status: the local build rehearsal and response-hardening checks pass. An actual
staging deployment is **not** performed: it requires a target, domain and secret
store, which are the FE075 input **FO-05**. This runbook is written so the
deployment is a repeatable procedure rather than an improvisation, and so the
gaps are named.

## 1. What is deployed

| Component | Artefact                       | Notes                                                 |
| --------- | ------------------------------ | ----------------------------------------------------- |
| Web       | `apps/web` Next.js build       | Static pages plus server routes for the console       |
| Gateway   | `apps/gateway` compiled output | Long-running service; owns the database               |
| Database  | PostgreSQL                     | Forward-only migrations applied at boot or explicitly |

The gateway and the web app are separate processes. The web app reaches the
gateway over `HEIMDALL_CONSOLE_API_URL` (server-side) and, for the browser stream
only, `NEXT_PUBLIC_HEIMDALL_BASE_URL`.

## 2. Build rehearsal (local, repeatable)

```bash
pnpm install
pnpm --filter @heimdall/contracts gen:check     # contracts not drifted
pnpm typecheck                                  # tsc -b across the workspace
pnpm --filter @heimdall/gateway build           # gateway output
pnpm --filter @heimdall/web build               # web output
pnpm bundle:budget                              # emitted JS/CSS within budget
node scripts/check-boundaries.mjs               # no cross-module imports
```

A build is releasable only when every line above is green **and** the full suite
passes with a disposable database:

```bash
TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5434/heimdall_test pnpm test
```

## 3. Environment handling

- Every runtime variable is named in `.env.example`; no value lives in the repo.
- Only `NEXT_PUBLIC_*` names reach the browser. A server-only name given a public
  prefix fails the boundary test.
- A gateway with no connection-wrapping material still boots; it refuses a
  connection creation with a clear error instead of weakening encryption.
- `HEIMDALL_COOKIE_SECURE` defaults to secure in production. Authenticated cookies
  must work on the selected origins and nowhere else.

## 4. Response hardening (implemented)

`apps/web/next.config.mjs` sets, on every path:

| Header                       | Value                                              |
| ---------------------------- | -------------------------------------------------- |
| `Content-Security-Policy`    | see below                                          |
| `X-Content-Type-Options`     | `nosniff`                                          |
| `Referrer-Policy`            | `strict-origin-when-cross-origin`                  |
| `X-Frame-Options`            | `DENY`                                             |
| `Permissions-Policy`         | camera/microphone/geolocation/payment all disabled |
| `Cross-Origin-Opener-Policy` | `same-origin`                                      |
| `Strict-Transport-Security`  | `max-age=31536000; includeSubDomains`              |

The CSP is strict for `default-src`, `object-src`, `base-uri`, `form-action`,
`frame-ancestors` and `connect-src` (which lists only the app origin and the
configured gateway origin). It permits inline script and style because the static
site uses Next.js's hydration bootstrap.

**Recorded limitation:** `script-src` is not nonce-based. Moving to a nonce would
force every static page to render dynamically, trading real caching for a marginal
gain. This is a deliberate, documented trade, not an oversight; revisit if a
nonce can be applied without giving up static rendering.

## 5. Health checks

| Check     | Path            | Meaning                                     |
| --------- | --------------- | ------------------------------------------- |
| Liveness  | `/health/live`  | The process is up                           |
| Readiness | `/health/ready` | Dependencies (database, catalog) are usable |
| Metrics   | `/metrics`      | Redacted Prometheus text; **keep private**  |

Point the platform liveness probe at `/health/live` and the readiness probe at
`/health/ready`. Do not expose `/metrics` publicly: it is redacted but internal.

## 6. What must stay private

- `/metrics` — redacted, still internal.
- The `/admin` operator console — separate permission domain, `noindex`.
- The database — never reachable from the public network.

## 7. Release stages

Three stages, kept separate so a preview can never be mistaken for a release:

1. **Preview** — static site and docs only; no live inference, no real provider.
2. **Private beta** — invite-only admission, real accounts, BYOK connections.
3. **Live** — requires founder release approval (FE075) and is **not** performed
   by this runbook.

Admission mode is server-controlled (`admission.config`), defaulting to
invite-only. A preview deployment must not be presented as a live release.

## 8. Rollback

Because the database is forward-only, rollback is a **deployment** rollback, not
a migration reversal:

1. Redeploy the previous known-good web and gateway artefacts together. They are
   versioned as a pair; do not roll back one without the other.
2. Confirm `/health/ready` is green on the previous build.
3. Run the smoke test in section 9.
4. If a migration introduced a defect, do **not** hand-edit the database. Apply a
   new forward migration that corrects it, and record the incident.

A migration is never dropped or reverted in place. This is why every migration is
additive and every destructive action (retention, deletion) is a separate, audited
job rather than a schema change.

## 9. Post-deploy smoke test

```bash
curl -fsS https://<origin>/health/live
curl -fsS https://<origin>/health/ready
curl -fsS -o /dev/null -w '%{http_code}\n' https://<origin>/          # expect 200
curl -fsS -o /dev/null -w '%{http_code}\n' https://<origin>/console   # expect a redirect to sign-in
```

Then confirm in a browser that the console redirects an unauthenticated visitor to
sign-in and that the response carries the headers in section 4.

## 10. Not done here (and why)

| Item                         | Blocker                                 |
| ---------------------------- | --------------------------------------- |
| Staging deployment           | FO-05: target, domain, secret store     |
| Container image rehearsal    | No container engine in this environment |
| Domain and callback setup    | FO-01 (IdP redirect URIs) and FO-05     |
| Email delivery configuration | FO-04                                   |
| Public activation            | Founder release approval (FE075)        |

Nothing in this runbook authorises a public deployment.
