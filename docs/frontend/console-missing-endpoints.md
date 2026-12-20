# Two console screens call endpoints the gateway never implemented

Date: 2026-09-28. Found by **logging in to the running product and opening every console
screen** — not by a test. Recorded before fixing, because the diagnosis is the valuable
part and the fixes are bounded.

## How this was found

The console and admin surfaces had never been opened in a browser: every prior check was
an HTTP-contract test against endpoints that exist, plus a route sweep that only
confirmed a page returns _something_. Signing in for the first time (password auth with
`HEIMDALL_EMAIL_DELIVERY=console`, admission left on its fail-closed invite-only default
with one allowlisted address) and walking all twenty routes produced:

**18 of 20 screens work.** All five `/admin` screens work. Two return **404**.

| screen                 | calls                                        | gateway actually has                                       |
| ---------------------- | -------------------------------------------- | ---------------------------------------------------------- |
| `/console/models`      | `GET /console/v1/workspaces/:id/models`      | only `/v1/models` — the **API-key** route                  |
| `/console/connections` | `GET /console/v1/workspaces/:id/connections` | only `/console/v1/**operator**/workspaces/:id/connections` |

Neither is a mis-wired path. `ConsoleAuthDeps` has no `models` and no `connections`
service, so those routes were **never registered** — the pages were built against
endpoints that were never written. `/console/models` fails with
`{"message":"Route GET:/console/v1/workspaces/.../models not found"}`.

## Why the tests did not catch it

The HTTP-contract tests exercise the endpoints that exist. The console pages call a
_different_ path from the one the API exposes (`/v1/models` is tenant-keyed and reached
with an API key; the console is session-keyed and reached with a cookie), so no test
covered the console path. The route sweep in the W17 evidence confirmed each page renders
and has one `h1` — it did not assert that the page's data loaded, and an error boundary
still renders a heading.

## What a fix needs

Both are now bounded, because the hard parts already exist:

- **Connections** — `modules/connections` already exposes the list the operator route
  uses (`connections.list(accountId, workspaceId)`), and that service authorises by
  membership rather than by operator status. The console route is a near-copy of the
  operator route with `requireSession` instead of `requireOperator`.
- **Models** — `modules/catalog/application/projection.ts` already exports exactly the
  shape the page renders (`projectModel`, `queryModels`, with availability, prices,
  evidence freshness and the `unavailableReasons` vocabulary). What is missing is the
  orchestration: resolve the effective policy the way the invocation path does, project
  the active snapshot, and return `{ models, catalogStatus, revision }`.

Two details must be settled rather than guessed:

1. **`catalogStatus` vocabulary.** The page defaults it to `unavailable` and the gateway
   sends nothing today. The projection's own vocabulary is
   `live | stale | fixture | unavailable`. This should come from the console-contracts
   schema rather than be invented here.
2. **Workspace → tenant.** `identity/application/keys.ts` sets
   `tenantId: workspaceId`, so the two identifiers coincide — but that should be
   confirmed as a contract rather than relied on as a coincidence, because a models
   projection scoped to the wrong tenant would disclose another tenant's catalogue.

## Status: both fixed and verified in a browser

| route                  | screen                    | before | after                                                                                                                          |
| ---------------------- | ------------------------- | ------ | ------------------------------------------------------------------------------------------------------------------------------ |
| `/console/connections` | Connections and readiness | 404    | **200** — "Account: ready · Inference: not ready", with the per-component readiness table                                      |
| `/console/models`      | Models                    | 404    | **200** — "Catalog: **fixture**", showing `synth-code-1a` at `unknown (fixture_record)`, 96,000 context, 12.50 USD per million |

**What was added.** `ConsoleAuthDeps` gained two optional services, so the routes
register only when the capability is present — the same pattern as every other console
surface. The route bodies forward to injected services rather than reaching into
modules, and each is session-scoped and CSRF-free only because it is a read:
`GET /console/v1/workspaces/:id/connections` authorises through the connections service
(membership plus `connection:read`) and returns metadata only;
`GET /console/v1/workspaces/:id/models` resolves the platform baseline narrowed by the
workspace's own published policy, exactly as `/v1/models` does, then runs each record
through the catalog module's own `projectModel`, so there is no second, divergent
reading of the policy.

Three details were settled rather than guessed:

1. **`catalogStatus`** comes from the console-contracts enum
   (`live | stale | unavailable | fixture`). The route reports `unavailable` for an
   empty catalogue and `fixture` when every visible record is a fixture. `stale` is not
   derivable from what the snapshot exposes, so it is never sent rather than invented.
2. **The response is contract-exact.** The schema declares
   `additionalProperties: false` with only `models`, `catalogStatus` and `pagination`, so
   an earlier `revision` field was removed rather than left in. The page reads `revision`
   defensively and shows a dash.
3. **Workspace → tenant** is `tenantId: workspaceId`, as
   `identity/application/keys.ts` already binds when it issues a key. It is now recorded
   in `main.ts` beside the wiring rather than left as a coincidence to rediscover.

**How the fix was verified.** Not by the tests: by signing in to the running server and
opening both screens. The catalogue also had to be published (`bootstrap-example`) before
the Models screen had anything to show, which is itself worth knowing — an empty
catalogue is reported as `unavailable`, not as a successful empty list.

**Coverage:** three route-level tests were added to `console-auth-http.test.ts` — the
contract key set (which is the test, given `additionalProperties: false`), that only
documented filters are forwarded, that a service error maps onto its own status rather
than a 500, and that both routes refuse an anonymous caller while keying the actor to the
session. They use injected stubs on purpose: the journey test constructs its own
dependencies, so asserting there would have exercised a hand-written stub rather than
`main.ts`'s wiring, which is what was actually missing. The **wiring** is verified
end-to-end in a browser instead, against the running server.

| route                   | screen                    | result                                        |
| ----------------------- | ------------------------- | --------------------------------------------- |
| `/console`              | Overview                  | ok — set-up checklist reads "2 of 6 complete" |
| `/console/applications` | Applications              | ok                                            |
| `/console/keys`         | API keys                  | ok                                            |
| `/console/connections`  | Connections and readiness | **404**                                       |
| `/console/models`       | Models                    | **404**                                       |
| `/console/policies`     | Policies                  | ok                                            |
| `/console/tools`        | Tools                     | ok                                            |
| `/console/routes`       | Route preview             | ok                                            |
| `/console/playground`   | Playground                | ok                                            |
| `/console/requests`     | Activity                  | ok                                            |
| `/console/usage`        | Usage                     | ok                                            |
| `/console/billing`      | Billing                   | ok                                            |
| `/console/team`         | Team                      | ok                                            |
| `/console/support`      | Support                   | ok                                            |
| `/console/settings`     | Settings                  | ok                                            |
| `/admin`                | Platform overview         | ok                                            |
| `/admin/flags`          | Feature flags             | ok                                            |
| `/admin/budget`         | Test budget               | ok                                            |
| `/admin/registration`   | Registration              | ok                                            |
| `/admin/support`        | Support inbox             | ok                                            |
