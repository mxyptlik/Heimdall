# Security Review: Heimdall

| Field             | Value                                                                                                                                                                                                                                                                |
| ----------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Target            | Heimdall — self-hostable model-routing gateway (monorepo: `apps/gateway`, `apps/web`, `packages/*`, `integrations/*`)                                                                                                                                                |
| Base revision     | `49baf03`                                                                                                                                                                                                                                                            |
| Review date       | 2026-09-28                                                                                                                                                                                                                                                           |
| Method            | Codex Security diff-scan workflow — threat model, ranked inputs, scoped deep review, validation, attack path                                                                                                                                                         |
| Report provenance | Reconstructed 2026-10-06 from the retained findings record (`docs/frontend/webgl-w18-security-scan.md`); the workflow's original `report.md` was not retained. Validated and rendered with the plugin's own `validate_report_format.py` and `render_report_html.py`. |
| Findings          | 4 (all fixed); 1 closed residual, 2 open residuals, 1 coverage limitation                                                                                                                                                                                            |

## Scope

- **In scope:** every file changed since the base revision, ranked into `rank_input.csv` (294 rows) and `deep_review_input.csv` under the scan root.
- **Deep-reviewed in full:** the gateway backend (approximately 50 files).
- **Sampled, not swept:** the web application, the SDKs and the shared packages.
- **Out of scope:** dependency supply-chain inspection, live provider traffic, deployed infrastructure, and the second deformed-transport review.
- **Environment:** local development stack only; no production credentials or customer data were used.

## Threat Model

The retained repository threat model (`threat_model.md`, scan root) describes Heimdall as a
self-hostable model-routing gateway: an application sends a workload request, the gateway
decides which model and which tools to use under customer policy, then invokes the provider.
The model's load-bearing points, used to rank the findings below:

- **Assets:** tenant isolation between workspaces; provider credentials; console sessions and
  CSRF tokens; policy and budget controls; audit records.
- **Trust boundaries:** browser to console HTTP (session plus CSRF); API key to gateway
  (tenant scoping); gateway to provider endpoints (URL selection and egress); tenant to tenant
  (every read and write must carry the workspace).
- **Invariants:** an id alone is never sufficient authorization; policy and limits may only be
  narrowed by a lower-privileged actor; budgets must bound spend before work is dispatched;
  secrets must not leave through diagnostics or logs.
- **Failure classes ranked first:** cross-tenant access, server-side request forgery through
  endpoint selection, false-success responses, and resource exhaustion.

## Findings

### [1] Cross-tenant invitation revocation

| Field                | Value                                                                                                                                                                                                                   |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Severity             | High                                                                                                                                                                                                                    |
| Confidence           | High                                                                                                                                                                                                                    |
| Confidence rationale | Predicate and sibling operations verified in source; the cross-tenant attempt is exercised by a passing regression test.                                                                                                |
| Category             | Multi-tenant authorization                                                                                                                                                                                              |
| CWE                  | CWE-639                                                                                                                                                                                                                 |
| Affected lines       | `apps/gateway/src/modules/identity/adapters/workspaces-postgres.ts` (revoke predicate), `apps/gateway/src/modules/identity/application/workspaces.ts` (revoke service), `apps/gateway/src/http/console-auth.ts` (route) |

#### Summary

`identity.invitations` was revoked by id with no workspace predicate. An administrator of
workspace A could revoke a pending invitation belonging to workspace B by supplying its id
alone — cross-tenant denial, and a violation of the model's rule that an id is never
sufficient authorization.

#### Validation

The reviewer read the revoke path end to end. Every sibling operation in the same service
compares the workspace after fetching by id; the revoke path did not. The fix adds
`workspace_id` to the predicate, and the regression test
`refuses to revoke an invitation that belongs to another workspace` proves both the refusal
and that the true owner can still revoke.

#### Dataflow

`POST /console/v1/workspaces/:workspaceId/invitations/:invitationId/revoke` → session and
CSRF checks → `workspaces.revokeInvitation(actorAccountId, workspaceId, invitationId)` →
store `UPDATE identity.invitations ... WHERE id = $1 AND workspace_id = $2 ...`.

#### Reachability

An authenticated workspace member with a role permitted to revoke invitations, from any
network position. CSRF protection applies, so the attack requires a session the attacker
already controls — the impact is cross-tenant rather than unauthenticated.

#### Severity

High: a tenant can affect another tenant's pending access decisions by guessing or obtaining
an opaque id. No disclosure of invitation contents or credentials was demonstrated.

#### Remediation

Fixed. The predicate carries the workspace, and the regression test above holds the
invariant "an id is never sufficient authorization" in place.

### [2] IPv6 SSRF bypass in provider endpoint validation

| Field                | Value                                                                                                                                                                   |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Severity             | High                                                                                                                                                                    |
| Confidence           | High                                                                                                                                                                    |
| Confidence rationale | The reviewer replicated the shipped function and executed it, demonstrating the bypass; ten blocked IPv6 forms and the public-literal control are now covered by tests. |
| Category             | Server-side request forgery / input validation                                                                                                                          |
| CWE                  | CWE-918                                                                                                                                                                 |
| Affected lines       | `apps/gateway/src/modules/connections/domain/connections.ts` (endpoint validation, blocked-address matching, IPv4-mapped handling)                                      |

#### Summary

The private-address refusal compared a bare IPv6 literal, but the WHATWG URL parser
serializes an IPv6 host with brackets: `new URL('https://[::1]/').hostname` is `[::1]`, so a
comparison against `::1` could never match. `https://[::1]/`, `[fe80::1]`, `[fd12:3456::1]`,
`[::ffff:127.0.0.1]` and `[::ffff:7f00:1]` were all allowed without the private-network
consent flag.

#### Validation

The reviewer executed the shipped function against each form and captured the before state.
After the fix, the tests cover ten blocked IPv6 forms (loopback, link-local, unique-local and
IPv4-mapped spellings, including the hexadecimal-pair form `::ffff:7f00:1`), a public IPv6
literal that must still pass, and the unspecified IPv4 range.

#### Dataflow

Console or API endpoint input → connection validation → host extraction → private-address
match → refusal unless `allowPrivateNetwork` is set. The bypass skipped the refusal for
bracketed IPv6 hosts; the fix strips brackets before matching and shares one
`isBlockedIpv4` check across plain, mapped and hexadecimal-pair spellings.

#### Reachability

An authenticated tenant able to create or update a connection endpoint, which is the
intended feature surface. The impact is the gateway being used to probe private networks,
subject to provider call egress.

#### Severity

High: SSRF against internal addresses is a standard escalation path, and the bypass made the
existing control ineffective for an entire address family. No exploitation against a live
deployment was attempted.

#### Remediation

Fixed. Brackets are stripped before matching, `0.0.0.0/8` and unspecified ranges are refused,
and the mapped-address forms delegate to a single shared IPv4 checker.

### [3] Limits narrowing check was scale-sensitive, and a null cleared the cap

| Field                | Value                                                                                                                                                        |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Severity             | Medium                                                                                                                                                       |
| Confidence           | High                                                                                                                                                         |
| Confidence rationale | The comparison logic was demonstrated directly; the fix routes it through the canonical scaled-decimal parser and the clearing case is now refused.          |
| Category             | Business logic / policy enforcement                                                                                                                          |
| CWE                  | CWE-1284                                                                                                                                                     |
| Affected lines       | `apps/gateway/src/modules/invocation/application/usage.ts` (limit update and restrictive-only check), `apps/gateway/src/http/console-auth.ts` (limits route) |

#### Summary

The restrictive-only check compared dot-stripped integers instead of normalised decimals:
with an existing cap of `10.00`, a new value of `99` became `BigInt('1000')` versus
`BigInt('99')` — a ten-fold widening accepted as a narrowing. Separately, `amountMinor: null`
skipped both checks and wrote `NULL`, removing the ceiling entirely.

#### Validation

The fix goes through the canonical scaled-decimal comparison, and clearing a cap is refused
as the widening it is. The finding was latent in practice at review time — nothing in the
live path reads `access.limits` — and would have become a real budget-widening path the
moment limits were consumed at admission.

#### Dataflow

`PATCH /console/v1/workspaces/:workspaceId/limits` → session and CSRF checks →
`usage.updateLimit(actorAccountId, workspaceId, input)` → restrictive-only comparison →
store update.

#### Reachability

An authenticated workspace member permitted to edit limits. Because the check is the only
guard between a member and a widened ceiling, the latent state is a future risk rather than
a present one.

#### Severity

Medium: no live path consumed the value, so impact was prospective; the arithmetic itself was
wrong and the null case removed the control outright.

#### Remediation

Fixed. Comparison uses the normalised decimal representation, and `null` no longer clears a
cap.

### [4] The durable budget cap was not wired into the live invocation path

| Field                | Value                                                                                                                                                                                                                                                     |
| -------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Severity             | High                                                                                                                                                                                                                                                      |
| Confidence           | High                                                                                                                                                                                                                                                      |
| Confidence rationale | Repository-wide search showed the reservation machinery was called only from tests; the wired path is now proven by an HTTP test that observes the reservation before the provider is reached.                                                            |
| Category             | Resource control / financial guard                                                                                                                                                                                                                        |
| CWE                  | CWE-770                                                                                                                                                                                                                                                   |
| Affected lines       | `apps/gateway/src/http/server.ts` (ledger seeding and dispatch), `apps/gateway/src/modules/invocation/application/store-deps.ts`, `apps/gateway/src/modules/invocation/adapters/postgres.ts`, `apps/gateway/migrations/0025_budget_reservation_lease.sql` |

#### Summary

`reserveBudget` contained the cap comparison, the per-tenant advisory lock and exact
`numeric` arithmetic — but a repository-wide search found callers only in tests.
`settleBudgetReservation` and `reconcileUsage` had no production caller either, and the live
path built a fresh ledger per request, so simultaneous requests each observed the same
headroom.

#### Validation

The fix was verified at three levels: the store (lapsed rows excluded from both the held sum
and the cap comparison, release, a refused cross-tenant release, the sweep, and currency
scoping), the allowance arithmetic (including cases floating point gets wrong), and an HTTP
test proving the wiring reserves before the provider is reached — at exactly `120.000` for a
`100.00` cap — and releases once on the abort path. Against the live gateway, a planted lapsed
reservation was released on startup.

#### Dataflow

Invocation request → policy hard cap resolution → committed-spend and held-budget seeding →
reservation before dispatch (advisory lock, exact comparison, 20% overspend allowance) →
provider call → settle on every path, with a `finally` for normal paths, an `expires_at`
lease for leaked reservations, and a startup sweep for lapsed rows.

#### Reachability

Every invocation on a tenant with a hard cap. No special position is needed; the impact is
unbounded concurrent spend within a cap window.

#### Severity

High: a budget ceiling that simultaneous requests can walk past is not a ceiling. No live
overspend was observed; the defect is enforcement, not accounting.

#### Remediation

Fixed. Budget is held before dispatch and released on every path, with the lease and sweep
covering process death, and the 20% allowance applied wherever the cap is compared so the
in-memory ledger and the durable reservation cannot disagree.

### Recorded residuals and coverage

| Item                                                         | State                                                                                                                                                   |
| ------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Held-sum mixed currencies across a tenant's rows             | Closed 2026-09-28: the cap comparison now filters on the reservation currency, with a regression test holding a EUR reservation against a EUR cap.      |
| A DNS name that resolves privately passes the endpoint check | Open, inherent: validating a hostname without resolving it cannot catch private resolution, and the residual is recorded rather than silently accepted. |
| Strict concurrent budget enforcement under load              | Unit and HTTP verified; a load test requires a deployed origin and has not been run.                                                                    |
| Web, SDK and package surfaces swept file-by-file             | Not done; the gateway backend was the deep-reviewed surface. This is why the review is recorded as scoped rather than a completed full sweep.           |
