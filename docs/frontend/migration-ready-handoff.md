# Frontend completion evidence and migration-ready handoff (FE062)

Status: the handoff package is **prepared**. Final acceptance is gated on FE075
(the founder's external inputs and release approval), so this card is not claimed
complete. Everything below describes what exists at this revision, verified by the
commands given.

## 1. Build, test and deploy

```bash
pnpm install
pnpm typecheck                                   # tsc -b across the workspace
pnpm lint                                        # prettier --check
node scripts/check-boundaries.mjs                # module boundaries
pnpm --filter @heimdall/docs generate            # regenerate docs artifacts
pnpm --filter @heimdall/docs check               # docs not drifted
pnpm --filter @heimdall/web build                # web build
pnpm bundle:budget                               # emitted JS/CSS within budget
TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5434/heimdall_test pnpm test
```

Deployment and rollback are in [deployment-runbook.md](deployment-runbook.md).
The configuration manifest is in
[local-acceptance-and-config-manifest.md](local-acceptance-and-config-manifest.md).

## 2. The primary flows

Each flow is exercised by a test named beside it.

| Flow                       | What a developer must be able to explain                                           | Test                                |
| -------------------------- | ---------------------------------------------------------------------------------- | ----------------------------------- |
| Sign up and sign in        | The IdP owns credentials; Heimdall stores only an identity link and a session      | `identity-service`, `journey-e2e`   |
| Onboard to a first request | Workspace → application → policy → key → provider connection → verified request    | `journey-e2e`, `onboarding`         |
| Route a request            | Eligibility, hard gates, ranking; tools are selected, never executed               | `golden-route`, `eligibility`       |
| Read activity and cost     | Metadata only; certainty is labelled; uncertain never becomes a confirmed figure   | `activity-service`, `usage-service` |
| Manage keys                | Secret shown once, hash stored, revocation immediate                               | `api-keys-service`                  |
| Bring your own provider    | Secret wrapped, never returned; SSRF and private-target rules enforced server-side | `connections-service`               |
| Operate the platform       | Operator authority is separate from any workspace role                             | `operator-http`                     |
| Raise and answer support   | Internal notes never reach a customer response                                     | `support-service`, `support-http`   |
| Handle a privacy request   | Audit scoping, retention as a read bound, real deletion with owner + re-auth       | `management-service`                |

## 3. Status and evidence synchronisation

- Task statuses and their acceptance criteria live in
  [implementation-plan.md](implementation-plan.md).
- Every interactive control maps to its operation, authorisation and storage in
  [screen-operation-storage-register.md](screen-operation-storage-register.md).
- Verification records are appended in `brain.md` as `V-*` entries.

**No control is claimed complete without a backing operation.** Where a screen is
read-only or an action is deliberately absent, the register says so.

## 4. Release-stage limitations (explicit)

| Limitation                          | Why                                                                       |
| ----------------------------------- | ------------------------------------------------------------------------- |
| No live provider call has been made | Needs FO-07 credentials; the USD 2 budget is untouched                    |
| No real sign-in has occurred        | Needs an OIDC issuer (FO-01)                                              |
| No email has been sent              | Needs a sender and domain (FO-04); tickets record, delivery is suppressed |
| No staging deployment               | Needs a target and domain (FO-05)                                         |
| No container image built            | No container engine in this environment                                   |
| Package publication gated           | License decision (FO-06)                                                  |
| `script-src` CSP is not nonce-based | Documented trade; a nonce would force dynamic rendering                   |
| Charts are tables, not graphics     | The accessible table is the primary representation                        |
| Playwright browser journeys not run | The journey is driven through the production HTTP surface                 |
| Field performance not measured      | Needs a deployed origin                                                   |
| Screen-reader walkthrough not run   | A manual activity                                                         |

## 5. Branding assets

The delivered kit under `design/` is used as-is. Integration checks (checksum,
SVG safety, provenance, no bundled fonts) pass in
`apps/web/test/brand-assets.test.ts`. **Licensing is not complete**: the manifest
records `project license pending`, and publication waits on FO-06.

## 6. Migration contract suite (identified, NOT started)

Per the standing sequencing decision, the backend migrates to Python with FastAPI
**after** the TypeScript build is complete, and the migration is a separate,
independently verified effort. This section identifies the contracts the migration
must preserve; it does not begin the migration.

### The seam

The web app talks to the gateway only through HTTP. No web module imports a
gateway module; `scripts/check-boundaries.mjs` enforces that. This means the
backend can be replaced behind the same HTTP surface without touching the frontend,
provided the contracts below are preserved.

### Contracts the migration must satisfy

| Contract                         | Source of truth                                      | Consumer                 |
| -------------------------------- | ---------------------------------------------------- | ------------------------ |
| Native API request/response      | `packages/contracts/src/schemas/heimdall.v1.json`    | both SDKs, the console   |
| Console API                      | `packages/console-contracts`                         | `apps/web` server routes |
| OpenAPI document                 | Served by the gateway from its registered operations | docs, external clients   |
| Error envelope                   | `errorEnvelope` schema                               | every client             |
| Streaming frames                 | `streamEvent` schema                                 | the playground           |
| Session cookie and CSRF contract | `SESSION_COOKIE`, `x-csrf-token`                     | the web session adapter  |

### Contract tests that define "preserved"

- `packages/contracts/test/generation.test.ts` — artifacts byte-identical.
- `apps/gateway/test/http-routes.test.ts` — operations and schemas.
- `apps/gateway/test/invocation-http.test.ts` — the invocation envelope.
- `apps/gateway/test/journey-e2e.test.ts` — the whole customer path.
- `packages/docs/test/conformance.test.ts` — documented paths exist.

A Python implementation is complete only when these pass against it, or when
equivalent tests are written for it and pass. TypeScript completion does not
establish Python completion.

### What the migration must not change

- Money arithmetic (exact scaled-nanos, never floating point).
- The narrowing-only policy rule and its server-side enforcement.
- Tenant isolation and the separate operator permission domain.
- The forward-only migration discipline.
- The no-secret-in-audit and no-content-in-activity guarantees.

## 7. What remains for FE062 itself

Final acceptance requires FE075 to complete: the live checks run, the founder's
release approval recorded, and the statuses re-synchronised against real evidence.
Until then this card stays open, which is the honest state.
