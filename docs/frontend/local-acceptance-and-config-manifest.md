# Whole-product local acceptance and configuration manifest (FE074)

Date: 2026-09-26. This is the consolidation card. It does two things:

1. Records the **local scenario acceptance** actually run for each flow.
2. Collects every **deferred live check** into one configuration manifest, so the
   final activation stage is a single pass rather than a hunt.

Nothing here is a live verification. Where a check needs an external input, it is
labelled as deferred and points at its FO item. A dummy success is never counted
as live evidence.

## 1. Local scenario acceptance

Each row was run in this environment. The command column is what to re-run.

| Scenario                         | What it proves                                                                                                    | Command                                                             | Result |
| -------------------------------- | ----------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- | ------ |
| Account → request journey        | Fresh account → workspace → app → policy → key → **real authorized invocation** → activity → usage → revoke → 403 | `vitest run test/journey-e2e.test.ts` (with `TEST_DATABASE_URL`)    | pass   |
| BYOK connection                  | Create/rotate/revoke; secret never returned; SSRF and private-target rules                                        | `vitest run test/connections-service.test.ts`                       | pass   |
| Support lifecycle                | Ticket, reply, reopen, internal-note exclusion, outbox retry/dedupe                                               | `vitest run test/support-service.test.ts test/support-http.test.ts` | pass   |
| Operator domain                  | Non-operator 403, unauthenticated 401, CSRF required, invariant 422, cap not reset                                | `vitest run test/operator-http.test.ts`                             | pass   |
| Control-plane security           | CSRF including cross-session token, IDOR, owner-not-operator, deletion 403/428                                    | `vitest run test/security-integration.test.ts`                      | pass   |
| Audit, retention, export, delete | Scoping, redaction, real purge, closure completion                                                                | `vitest run test/management-service.test.ts`                        | pass   |
| Analytics privacy                | Disabled/denied records nothing; content cannot persist; demo ≠ revenue                                           | `vitest run test/analytics-service.test.ts`                         | pass   |
| Onboarding honesty               | Verified-request step cannot be faked                                                                             | `vitest run test/onboarding.test.ts`                                | pass   |
| Migrations                       | Forward-only, GRANT/REVOKE direction, schema-created-before-use                                                   | `vitest run test/postgres-migrations.test.ts`                       | pass   |
| Documentation conformance        | Valid frontmatter, resolving links, no secret, real route paths                                                   | `pnpm --filter @heimdall/docs test`                                 | pass   |
| Snippet/SDK parity               | Snippets match the shipped SDKs; no secret or internal host                                                       | `pnpm --filter @heimdall/web test`                                  | pass   |
| Accessibility + responsive       | alt, labels, focus, captions, reduced motion, one h1, no clipped width                                            | `pnpm --filter @heimdall/web test`                                  | pass   |
| Bundle budget                    | Build within documented JS/CSS budget                                                                             | `pnpm bundle:budget` (after a web build)                            | pass   |
| Boundaries                       | No cross-module import violations                                                                                 | `node scripts/check-boundaries.mjs`                                 | pass   |

Full suite at this revision: `pnpm test` with `TEST_DATABASE_URL` set. The web
suite (`pnpm --filter @heimdall/web test`) and the docs suite are separate.

### Two real defects found by running these

- **Usage read** selected a `reserved_minor` column that does not exist, and the
  decimal aggregation only tolerated SQL `null` while Postgres returns `undefined`
  for an absent column. Both fixed; the journey test covers them.
- **Workspace status check** in migration 0010 omitted `closed`, so the deletion
  path could never complete. Migration 0022 widens the constraint; the management
  test covers it.

## 2. Configuration manifest (deferred live checks)

One row per external input. **No value is recorded here** — only the name and what
it unblocks.

| #   | Input                                                              | FO item | What it unblocks                             | Where it is read                        |
| --- | ------------------------------------------------------------------ | ------- | -------------------------------------------- | --------------------------------------- |
| 1   | OIDC issuer, client id/secret, redirect URIs                       | FO-01   | Live sign-in, signup, recovery, session flow | `HEIMDALL_OIDC_*`                       |
| 2   | Google and GitHub app credentials                                  | FO-02   | Live social login                            | provider config in the IdP              |
| 3   | Apple login (optional, default **disabled**)                       | FO-03   | Nothing unless requested                     | IdP config                              |
| 4   | Sender, sending domain, SPF/DKIM/DMARC                             | FO-04   | Real ticket and invitation mail              | `HEIMDALL_SUPPORT_RECIPIENT` + sender   |
| 5   | Deployment target, domain, secrets storage                         | FO-05   | Any hosted deployment                        | environment + secret storage            |
| 6   | Project distribution license                                       | FO-06   | Any publication of packages or images        | founder decision                        |
| 7   | Initial real models, provider credentials, optional local endpoint | FO-07   | Live inference                               | provider connection (BYOK)              |
| 8   | Classifier credentials and funding identity                        | FO-08   | Live classification                          | `HEIMDALL_JUDGE=jev` + `JEV_*`          |
| 9   | Retention values and reviewed legal/privacy text                   | FO-09   | Binding privacy notice and terms             | `management.retention_policy`, `/legal` |
| 10  | Launch admission mode (default **invite-only**)                    | FO-10   | Public or invite-only release                | `admission.config`                      |
| 11  | Verified founder bootstrap for the operator account                | FO-11   | Platform operator access                     | `HEIMDALL_OPERATOR_BOOTSTRAP_EMAILS`    |

Runtime variables are all named in `.env.example` (49 documented names). No value
lives in the repository, and a gateway boots without any of the optional ones —
each refuses its own feature with a clear message rather than degrading silently.

## 3. Asset preview index

Assets delivered under `design/`, with the preview entry point per group. The kit
is used as delivered; nothing here is regenerated.

| Group         | Location                      | Preview                                      |
| ------------- | ----------------------------- | -------------------------------------------- |
| Brand marks   | `design/brand/exports/`       | `design/preview.html`, `preview-desktop.png` |
| Brand guide   | `design/brand/brand-guide.md` | document                                     |
| Tokens        | `design/tokens/`              | `design/tokens/heimdall.css`                 |
| Illustrations | `design/illustrations/`       | served from `apps/web/public/illustrations/` |
| Social cards  | `design/social/`              | images                                       |
| UX contracts  | `design/ux/`                  | journeys and states                          |

The token copy in `apps/web/src/styles/tokens.css` records the source SHA-256 of
the design master; a divergent hand-edit is a defect. Bundled IBM Plex fonts are
**not** claimed.

## 4. Deferred items that are not external inputs

These need a runtime this environment lacks, and are recorded rather than claimed:

| Item                             | Why deferred                            | Unblocked by                  |
| -------------------------------- | --------------------------------------- | ----------------------------- |
| Container image rehearsal        | No container engine in this environment | A host with Docker            |
| Linux CI end-to-end job          | Authored, never executed remotely       | A CI runner                   |
| Field LCP/INP/CLS                | Needs a deployed origin                 | FO-05 deployment              |
| Screen-reader walkthrough        | A manual activity                       | A person with a screen reader |
| Live provider conformance (T047) | Needs a second hosted family            | FO-07                         |

## 5. What this card does NOT do

- It does **not** mark anything live. Every live check is deferred to FE075.
- It does **not** publish. Publication is gated on FO-06 and founder approval.
- It does **not** spend the test budget. No provider call has been made.
