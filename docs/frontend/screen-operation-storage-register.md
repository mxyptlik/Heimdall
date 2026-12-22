# Screen, operation and storage traceability (FE068)

Updated: 2026-09-27. This register answers the question FE068 poses: **for every
interactive control, is there a real server operation behind it, and where does it
actually persist?**

Two rules make this register trustworthy:

1. A control with no backing operation is **not listed as working**. Where a screen
   is read-only, it says so.
2. The storage column names a real table from a numbered migration, not a plan.

The registered operations are maintained in `apps/gateway/src/http/console-auth.ts`
and `console-operator.ts`; the console schema is in `packages/console-contracts`. The
operator surface is a separate permission domain: authority comes from an explicit
account ID or a verified identity matching `HEIMDALL_OPERATOR_BOOTSTRAP_EMAILS`, never
from a workspace role.

## Customer console screens

| Screen                                  | Control                                   | Operation                                            | Authorized by                                                      | Storage                                                                            | Test evidence                                                               |
| --------------------------------------- | ----------------------------------------- | ---------------------------------------------------- | ------------------------------------------------------------------ | ---------------------------------------------------------------------------------- | --------------------------------------------------------------------------- |
| `/signin`, `/signup`                    | Available authentication methods (read)   | `GET /console/v1/auth/methods`                       | Public, configuration booleans only                                | None                                                                               | `password-session-wiring`, `auth-options`                                   |
| `/signin`, `/signup`                    | Google sign in / create account           | `GET /console/v1/auth/login` → IdP → `/callback`     | Verified IdP identity + admission gate                             | `identity.accounts`, `external_identities`, `sessions`, `login_states`             | `identity-service`; live Google callback remains unverified                 |
| `/signup`                               | Email/password signup with profile fields | `POST /console/v1/auth/register`                     | Admission gate; verification required before session               | `identity.accounts`, `password_credentials`, `email_challenges`                    | `password-auth-domain`, `auth-forms`; DB lifecycle test remains a live gate |
| `/signin`                               | Email/password sign-in                    | `POST /console/v1/auth/password/login`               | Password check + verified email                                    | `identity.password_credentials`, `sessions`                                        | `password-session-wiring`; not a live browser credential test               |
| Signup/sign-in form, verification phase | Verify email / resend OTP                 | `POST /console/v1/auth/email/verify`, `…/resend`     | Purpose-bound challenge, expiry, attempt limit and resend cooldown | `identity.email_challenges`, `accounts`, `sessions`                                | `password-auth-domain`; console delivery is temporary development-only      |
| Sign-in form, recovery/reset phases     | Request recovery / reset password         | `POST /console/v1/auth/password/recovery`, `…/reset` | Generic recovery response; valid recovery challenge to reset       | `identity.email_challenges`, `password_credentials`, `sessions` (revoked on reset) | `password-auth-domain`; live mail is not configured                         |
| `/console`                              | Set-up checklist (read)                   | `GET …/onboarding`                                   | `usage:read`                                                       | Derived from `applications`, policy, keys, `request_activity`                      | `onboarding`                                                                |
| `/console/applications`                 | Create application                        | `POST …/applications`                                | `application:write`                                                | `identity.applications`                                                            | `applications-service`                                                      |
| `/console/applications`                 | Archive application                       | `PATCH …/applications/:id`                           | `application:write`                                                | `identity.applications`                                                            | `applications-service`                                                      |
| `/console/keys`                         | Issue key (secret shown once)             | `POST …/applications/:id/keys`                       | `key:write`                                                        | `access.gateway_api_keys` (+ `access.tenants`)                                     | `api-keys-service`                                                          |
| `/console/keys`                         | Revoke key                                | `POST …/keys/:keyId/revoke`                          | `key:write`                                                        | `access.gateway_api_keys`                                                          | `api-keys-service`                                                          |
| `/console/keys`                         | Rotate key                                | `POST …/keys/:keyId/rotate`                          | `key:write`                                                        | `access.gateway_api_keys`                                                          | `api-keys-service`                                                          |
| `/console/policies`                     | Publish policy version                    | `POST …/policies/publish`                            | `policy:publish`                                                   | `access.policy_versions`                                                           | `access-policy`                                                             |
| `/console/routes`                       | Route dry run (+ snippet, eliminations)   | `POST /v1/routes`                                    | scoped API key                                                     | none (dry run)                                                                     | `journey-e2e`, `http-routes`                                                |
| `/console/playground`                   | Live JSON invocation                      | `POST /v1/invocations`                               | scoped API key                                                     | `invocation.*`, `routing.*`                                                        | `invocation-http`, `journey-e2e`                                            |
| `/console/playground`                   | SSE stream + stop                         | `POST /v1/invocations` (`text/event-stream`)         | scoped API key                                                     | same as above                                                                      | `playground-stream`                                                         |
| `/console/models`                       | Model browser (read)                      | `GET /v1/models`, `GET …/readiness`                  | scoped key / `usage:read`                                          | `catalog.snapshots`                                                                | `model-projection`                                                          |
| `/console/tools`                        | Create tool version                       | `POST …/tools`                                       | `tool:write`                                                       | `tools.tool_definitions`                                                           | `tool-library`                                                              |
| `/console/connections`                  | Create / rotate / revoke connection       | `POST …/connections`, `…/rotate`, `…/revoke`         | `connection:write`                                                 | `connections.connections`, `connections.secrets`                                   | `connections-service`                                                       |
| `/console/requests`                     | Activity list / attempt detail (read)     | `GET …/activity`, `GET …/activity/:requestId`        | `activity:read`                                                    | `invocation.request_activity`, `invocation.attempts`                               | `activity-service`                                                          |
| `/console/usage`                        | Usage summary (read)                      | `GET …/usage`                                        | `usage:read`                                                       | `invocation.usage_ledger` + `request_activity`                                     | `usage-service`                                                             |
| `/console/usage`                        | Change limit                              | `POST/PATCH …/limits`                                | `limits:write`                                                     | `access.limits`                                                                    | `usage-service`                                                             |
| `/console/billing`                      | Demo plan / checkout                      | `GET …/billing/plans`, `POST …/billing/checkout`     | `billing:demo`                                                     | `billing.demo_*` (isolated; cannot touch real spend)                               | `billing-service`                                                           |
| `/console/team`                         | Invite / change role / remove             | `POST …/members`, `PATCH`/`DELETE …/members/:id`     | `member:*`                                                         | `identity.memberships`, `identity.invitations`                                     | `workspaces-service`                                                        |
| `/console/support`                      | Raise ticket (idempotent)                 | `POST …/support/tickets`                             | write role + verified session                                      | `support.tickets`, `messages`, `events`, outbox                                    | `support-service`, `support-http`                                           |
| `/console/support/:id`                  | Reply / reopen                            | `POST …/support/tickets/:id/replies`                 | write role                                                         | `support.messages`, `support.events`                                               | `support-service`                                                           |
| `/console/settings`                     | Edit profile                              | `PATCH /console/v1/profile`                          | session                                                            | `identity.accounts`                                                                | `identity-service`                                                          |
| `/console/settings`                     | Revoke a session                          | `DELETE /console/v1/sessions/:sessionId`             | session (own sessions only)                                        | `identity.sessions`                                                                | `security-integration`                                                      |
| `/console/settings`                     | Retention window                          | `POST …/retention`                                   | owner/admin                                                        | `management.retention_policy` + `audit_events`                                     | `management-service`                                                        |
| `/console/settings`                     | Request export                            | `POST …/data/exports`                                | `activity:export`                                                  | `management.data_jobs`                                                             | `management-service`                                                        |
| `/console/settings`                     | Request deletion                          | `POST …/data/deletion` → `…/cancel`                  | owner **+ fresh re-auth**                                          | `management.data_jobs`, `closure_requests`, real purge                             | `management-service`                                                        |
| `/console/settings`                     | Download diagnostics                      | `GET /console/v1/diagnostics/bundle`                 | session                                                            | none (generated, never uploaded)                                                   | `security-integration`                                                      |

## Operator console screens

| Screen                | Control                         | Operation                                               | Authorized by                                | Storage                                   |
| --------------------- | ------------------------------- | ------------------------------------------------------- | -------------------------------------------- | ----------------------------------------- |
| `/admin`              | Overview (read)                 | `GET /console/v1/operator/overview`                     | configured operator id only                  | `testing.budget`, `admission.config`      |
| `/admin/registration` | Mode, allowlist add/remove      | `POST …/registration/mode`, `POST`/`DELETE …/allowlist` | operator id                                  | `admission.config`, `allowlist`, `audit`  |
| `/admin/flags`        | Preview, history, set rule      | `GET …/flags/:id/preview`, `…/history`, `POST …/rules`  | operator id; protected invariants return 422 | `flags.registry`, `rules`, `rule_history` |
| `/admin/budget`       | Set cap                         | `POST …/budget/cap`                                     | operator id                                  | `testing.budget`, `testing.reservations`  |
| `/admin/support`      | Queue (read, filtered)          | `GET …/support/tickets`                                 | operator id **and not a workspace role**     | `support.tickets`                         |
| `/admin/support/:id`  | Assign / status / reply or note | `POST …/assign`, `…/status`, `…/messages`               | operator id                                  | `support.*`, `events`                     |

## Native API (customer-facing, scoped key)

| Operation            | Path                        | Idempotency       | Storage                                              |
| -------------------- | --------------------------- | ----------------- | ---------------------------------------------------- |
| Route (dry run)      | `POST /v1/routes`           | —                 | `routing.decision_metadata`, `prepared_route_claims` |
| Invoke (JSON or SSE) | `POST /v1/invocations`      | `Idempotency-Key` | `invocation.*`, `routing.*`                          |
| Tool selection       | `POST /v1/tools/select`     | —                 | none (pure)                                          |
| Outcome              | `POST /v1/outcomes`         | event key         | `feedback.outcome_events` (consent-scoped)           |
| Models               | `GET /v1/models`            | —                 | `catalog.snapshots`                                  |
| Compatibility        | `POST /v1/chat/completions` | `Idempotency-Key` | as invoke                                            |

## What is deliberately NOT an interactive control

These are stated so the absence is a decision, not an omission:

- **No "test connection" button that calls a provider.** It would spend budget from
  a browser action. Readiness reports state instead.
- **No payment form.** Billing is a demonstration; no card field exists anywhere.
- **No password field on `/console/settings`.** Passwords belong to the identity
  provider; the screen says so.
- **No attachments on support tickets.** Excluded to avoid an unimplemented upload
  and scanning surface.
- **No generic success toast for deletion.** The screen reports the job's real
  status and error.

## Verification commands

```
TEST_DATABASE_URL=postgresql://postgres@127.0.0.1:5434/heimdall_test pnpm test
pnpm --filter @heimdall/web test
pnpm bundle:budget
node scripts/check-boundaries.mjs
```

Live acceptance (a real IdP, a real provider, real mail) is **blocked on FE075**
external configuration. Nothing in this register depends on that: each row is a
local or contract check.
