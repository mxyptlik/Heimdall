# Heimdall client journeys, routes and page states (FE003)

Date: 2026-09-25. This is the navigation and state contract referenced by FE005 (permission model),
FE008 (wireframes) and the screen cards. It introduces **no tool execution and no managed task
CRUD**: the client shows requests, decisions and attempts, and reports caller-supplied outcomes.

## 1. Personas and journeys

### J1 — Visitor (unauthenticated)

`Landing (/)` → `Product (/product)` → `Models (/models)` → `Docs (/docs)` →
`Self-host (/self-host)` → `Sign up (/signup)`.
Success: the visitor can explain (a) Heimdall chooses the model and the tools, (b) their application
executes tools and owns conversation history, and (c) how to get a key. No inference runs.

### J2 — New solo developer (first key → first request)

`Sign up (/signup)` → `Verify email (/auth/verify)` → `Onboarding (/console/onboarding)` →
`Create application (/console/apps/new)` → `Policy (/console/policies)` →
`Key reveal (one time) (/console/keys)` → `Playground (/console/playground)` →
`Activity (/console/requests)` → `Usage (/console/usage)`.
Success (activation): a **server-side** request is admitted and appears in activity and usage with
the correct status. A demo completion or mock payment never satisfies this gate.

### J3 — Returning developer (diagnose a denied route)

`Console (/console/overview)` → `Activity list`, filter `status=rejected|failed` →
`Request detail` (decision → attempts → result) → open `Policy` at the version referenced by the
decision → adjust or confirm → re-run `Playground`/`Route preview`.
Success: the reason (policy floor, egress, evidence, budget, no-route) is legible and actionable.

### J4 — Workspace owner (team)

`Team (/console/team)` → `Invite (/console/team/invite)` → member accepts
(`/invite/:token`) → role change/remove → `Audit (/console/settings/audit)`.
Success: invited membership works; removed members lose access; the last owner cannot be removed.

### J5 — Self-host operator

`Self-host (/self-host)` → `Ready`/`Readiness (/console/settings/connections)` →
copy the local endpoint/config → run the gateway → point the console at it.
Success: missing provider or evidence is shown as **not ready**, never as ready-by-assumption.

### J6 — Mock-billing explorer

`Billing (/console/billing)` → `Plans (demo)` → `Checkout (demo)` → `Payment history (demo)` →
`Sample statement (watermarked)`.
Success: every step is labelled demo; duplicate checkout credits once in the sandbox ledger; no real
entitlement or limit changes.

## 2. Required path coverage (acceptance-relevant)

| Path             | Entry                           | Expected client behavior                                                                          | Owning cards        |
| ---------------- | ------------------------------- | ------------------------------------------------------------------------------------------------- | ------------------- |
| First key        | `/console/keys`                 | One-time reveal, `no-store`, never re-displayable; copy instruction                               | FE018, FE037        |
| First request    | `/console/playground`           | Real budget/policy; stream or JSON; selected vs actual model                                      | FE026, FE047        |
| Missing provider | `/console/settings/connections` | "Not configured" + operator/self-host steps; no fake key form                                     | FE021, FE043        |
| Rejected policy  | `/console/requests/:id`         | Reason codes, effective policy version, next action                                               | FE019, FE040, FE044 |
| Cancellation     | `/console/playground`           | Stop propagates; committed prefix preserved; cost may be uncertain                                | FE026, FE047        |
| Empty usage      | `/console/usage`                | Zero-state plus "make a request" CTA; unknown ≠ zero                                              | FE024, FE045        |
| Mock payment     | `/console/billing/checkout`     | success/decline/pending/cancel/duplicate scenarios, all labelled demo                             | FE027, FE046        |
| Support          | `/support` → `/console/support` | submit/list/reply; operator replies in a separate inbox; internal notes never visible to customer | FE066, FE067        |

## 3. Route inventory

Public (no session):

| Route                                                                   | Purpose               | Owning card | States to cover                           |
| ----------------------------------------------------------------------- | --------------------- | ----------- | ----------------------------------------- |
| `/`                                                                     | Landing               | FE029       | loading=n/a (static), stale=n/a           |
| `/product`                                                              | Product explanation   | FE030       | static                                    |
| `/use-cases/:slug`                                                      | coding / chat / RAG   | FE030       | static, empty-slug=404                    |
| `/models`, `/models/:candidate`                                         | Public model evidence | FE030       | loading, empty, stale, unavailable        |
| `/self-host`                                                            | Install guide         | FE030/FE048 | blocked-prerequisite state                |
| `/docs`, `/docs/*`                                                      | Guides + reference    | FE031–FE033 | loading, not-found, version notice        |
| `/support`                                                              | Support entry         | FE052/FE066 | unauthenticated → sign-in prompt          |
| `/status`, `/changelog`, `/legal/*`                                     | Trust/status/legal    | FE052       | stale, unavailable                        |
| `/signup`, `/signin`, `/auth/callback`, `/auth/verify`, `/auth/recover` | Identity handoff      | FE034       | loading, denied, expired, provider-outage |
| `/invite/:token`                                                        | Accept invitation     | FE049       | expired, revoked, already-accepted        |

Console (authenticated; server-authorized):

| Route                                                     | Purpose                          | Owning card | States to cover                                |
| --------------------------------------------------------- | -------------------------------- | ----------- | ---------------------------------------------- |
| `/console/overview`                                       | Activation + recent activity     | FE036       | loading, empty, error                          |
| `/console/onboarding`                                     | First-success checklist          | FE036       | step-wise, resumable, demo-vs-live             |
| `/console/apps`, `/console/apps/:id`, `/console/apps/new` | Applications                     | FE038       | empty, stale, forbidden, archive-confirm       |
| `/console/keys`                                           | API keys                         | FE037       | one-time reveal, expired, revoked, denied      |
| `/console/policies`, `/console/policies/:version`         | Policy editor/history            | FE040       | draft vs active, conflict, widening-denied     |
| `/console/routes/preview`                                 | Route-only inspector             | FE041       | no-provider, no-route, degraded classifier     |
| `/console/models`                                         | Tenant model view + compare      | FE039       | empty, stale, unknown fields                   |
| `/console/tools`, `/console/tools/:id`                    | Tool library + selection preview | FE042       | invalid schema, duplicate id, bundle overflow  |
| `/console/connections`                                    | Connection readiness             | FE043       | configured / unsupported / unavailable         |
| `/console/requests`, `/console/requests/:id`              | Activity + attempt detail        | FE044       | loading, empty, uncertain, cancelled           |
| `/console/usage`                                          | Usage + limits                   | FE045       | empty, partial, mixed-currency-denied          |
| `/console/billing/*`                                      | Mock billing                     | FE046       | success/decline/pending/cancel/duplicate       |
| `/console/playground`                                     | Live invocation                  | FE047       | streaming, stop, interrupted, blocked          |
| `/console/integrations`                                   | SDK/DSH/compat setup             | FE048       | unpublished-package notice                     |
| `/console/team`                                           | Members/roles/invites            | FE049       | expired invite, last-owner block               |
| `/console/settings/*`                                     | Account/security/data/audit      | FE050       | pending deletion, export status                |
| `/console/support`, `/console/support/:id`                | Customer support                 | FE067       | empty, reopened, delivery-failed               |
| `/console/settings/connections` (BYOK)                    | Provider connections             | FE070       | invalid endpoint, rotate/revoke, SSRF-rejected |

Platform (separate permission domain — operator only):

| Route                 | Purpose                                                              | Owning card |
| --------------------- | -------------------------------------------------------------------- | ----------- |
| `/admin`              | Overview: users, tenants, volume, failures, latency, cost, freshness | FE072       |
| `/admin/users`        | Search, verified status, activate/deactivate                         | FE072       |
| `/admin/tenants`      | Status, usage, limits, funding mode                                  | FE072       |
| `/admin/registration` | Invite-only/open + allowlist                                         | FE071/FE072 |
| `/admin/providers`    | Provider health (no plaintext secrets)                               | FE072       |
| `/admin/catalog`      | Ingestion status, review, publication                                | FE072       |
| `/admin/usage`        | BYOK/platform/classifier/demo separated                              | FE072       |
| `/admin/support`      | Support inbox, internal notes, assignment                            | FE067/FE072 |
| `/admin/flags`        | Feature registry, rules, preview, history, rollback                  | FE069/FE072 |
| `/admin/security`     | Audit + configuration readiness                                      | FE072       |
| `/admin/release`      | Final checklist + founder approval                                   | FE072/FE075 |

Console and `/admin` are **different permission domains**. A workspace owner is not a platform
operator, and the platform support role does not confer model/key/policy administration.

## 4. Page-state matrix (every screen)

| State         | Trigger                                 | Requirement                                                               |
| ------------- | --------------------------------------- | ------------------------------------------------------------------------- |
| `loading`     | request in flight                       | skeleton/spinner with accessible status; no layout shift                  |
| `empty`       | successful read, zero rows              | explanatory copy + the next action (e.g. "create a key")                  |
| `error`       | 5xx / network                           | message + request ID + retry where safe (never auto-retry paid inference) |
| `forbidden`   | 401/403                                 | sign-in prompt or "your role cannot do this", never a dead button         |
| `stale`       | revision/ETag mismatch                  | non-destructive conflict prompt; preserve the user's draft                |
| `unavailable` | dependency missing (provider, evidence) | what is missing + who can fix it                                          |
| `demo`        | fixture/mock region                     | persistent "Demo" label; never mixed with live totals                     |
| `unknown`     | field unmeasured                        | shown as unknown/—, never coerced to 0                                    |

## 5. Glossary (client-facing)

- **Application** — a configured workload binding (coding-agent / chat / RAG) that binds a policy
  version and machine keys.
- **Policy (version)** — immutable, restrictive-only rules: quality floor, latency, reliability,
  egress, budget, allow/deny/pin.
- **Decision** — one routing outcome: selected candidate, tools, reasons, dependency versions.
- **Attempt** — one dispatch to one candidate, with status, timing and usage; commits on first
  content.
- **Request / Activity** — the caller's unit of work. **Not** a managed task; no workflow controls.
- **Connection** — a BYOK provider endpoint + model identity, with write-only secrets.
- **Demo ledger** — isolated mock-billing balance; cannot change real budgets or entitlement.

## 6. Activation events (feed FE059/FE036)

`visited_docs` → `started_signup` → `verified_email` → `created_application` →
`published_policy` → `issued_key` → `first_authorized_request` (server-verified) →
`viewed_activity`. Mock-billing events are recorded in a separate stream and never counted as
revenue or activation. No credentials, prompts or outputs are included in events.

## 7. Support exits

Every error/forbidden/unavailable state offers a path: retry (when safe), adjust policy, configure a
connection, read the relevant docs anchor, or open a support ticket. Support deep-links carry the
request ID, not raw prompts.
