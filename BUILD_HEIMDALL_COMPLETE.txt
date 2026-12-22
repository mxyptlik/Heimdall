# Heimdall complete coding-agent build instruction

Copy this entire document as the coding agent's instruction. This replaces the earlier prompt. It authorizes implementation and local verification, not automatic public release. Latest user requirements and the platform-control amendment supersede earlier conflicting proposals in historical documents.

## Mission and completion boundary

Deliver the existing TypeScript gateway repairs and the complete approved public website, documentation, customer console and platform administrator dashboard. The repository contains planned work as well as partial implementations; establish truth before changing either. Do not rewrite working modules merely because they were not authored by you. Build bottom-up by explicit dependencies, continue without nudges, and keep independent work moving while external inputs wait.

There are currently 75 FE cards: 72 required and three deferred. This count is a baseline, not a substitute for reading the current plan. Preserve stable IDs and reconcile later approved changes. T IDs remain the backend plan; FE IDs include integration repairs and the client-management extension. Do not duplicate the same backend repair under both.

## Non-negotiable approved decisions

- Current backend remains TypeScript until complete. Do not start Python/FastAPI migration. The user's future backend preference is Python/FastAPI, and an SDK language does not authorize a backend change.
- Frontend is React + TypeScript + Next.js, using the existing gateway modular monolith through versioned APIs. Next.js server routes are thin presentation/session adapters, not a second business backend. Keep SDKs separate.
- BYOK is the default: a customer connects their own OpenRouter, OpenAI, Anthropic or supported compatible endpoint. Platform-funded inference is a separate optional mode with attributable accounting, not an implicit fallback.
- No real payment gateway, credit-card collection, commercial pricing promise or automatic paid resale. Mock billing remains isolated from real limits/entitlements.
- Every product capability has feature controls at platform, region, tenant and user scope, enforced server-side. Flags cannot turn off authorization, tenant isolation, accounting integrity or other safety invariants.
- Platform dashboard controls invite-only/open signup, including an email allowlist. Default production admission remains invite-only until the founder changes it.
- Required login capabilities: email/password, Google and GitHub. Apple is optional, initially disabled, and cannot block the first release.
- Full name/email/password required at registration; company/team, role, intended use and short bio optional. Credentials belong to the IdP, not profile storage.
- Founder owns public-release, paid-infrastructure and publication approval. Initial support recipient/admin identity: favoursam49@gmail.com, stored in operator configuration and provisioned only after identity verification through restricted bootstrap. An email match does not grant authority.
- TOTAL paid test allowance is USD 2.00, across all provider/classifier/evaluation calls and retries. Not per run or per task. No purchase of infrastructure is included.
- External setup and user configuration are collected at the very end through FE075. No immediate keys are required for local development. Retention values and project license are final-activation decisions, not permission to skip their implementation hooks.

## Asset kit: use the delivered files

The user specifically requires a pure coding agent to consume existing assets. Real files are now in design/. Inspect design/preview.html and design/assets-manifest.json before implementation.

Use:
- design/brand/exports/mark-light.svg and mark-dark.svg for theme-aware branding; mono/white alternatives supplied.
- design/brand/exports/wordmark-light.svg and wordmark-dark.svg for horizontal branding. SVG text uses a documented system font; stable PNG exports are also supplied. Do not claim these are outlined fonts.
- design/brand/exports/favicon.svg, favicon-16.png, favicon-32.png and app-icon-180/192/512.png for app identity.
- design/illustrations/heimdall-hero-light.png for the public hero. Keep heading/CTA in HTML. It is decorative artwork, not a runtime architecture diagram.
- design/illustrations/routing-overview.svg for conceptual routing explanation, with meaningful HTML context.
- design/illustrations/empty-activity.svg, empty-models.svg, empty-tools.svg, empty-support.svg with useful empty-state copy/actions.
- design/social/site-og.png and docs-og.png for social previews; editable SVG sources exist.
- design/tokens/heimdall.json and heimdall.css plus design/brand/brand-guide.md for styling.

Preserve original masters. Copy optimized delivery assets into the web public tree with traceability. Use normal build tooling for compression/responsive delivery; do not regenerate the artwork or invent new provider logos. No image generator is needed. Do not claim bundled IBM Plex fonts: none are included; the supplied system-font fallback is immediately usable. If you later package an open font, pin and retain its real license. Keep logo clear space/aspect ratio and theme variants. Never invert the hero to simulate a dark image. Brand assets exist, but responsive web integration/accessibility and final visual acceptance still require your checks.

## Execution stages and truthful status

Use TODO → IN_PROGRESS → LOCAL_COMPLETE → DONE where external checks apply. LOCAL_COMPLETE means implemented with passing local/contract evidence, not production verified. Record live verification as an explicit evidence field; never relabel a fake test as LIVE_VERIFIED. Tasks requiring only local evidence may go directly to DONE when all acceptance criteria pass.

Dependencies can consume LOCAL_COMPLETE evidence for local development while propagating the outstanding live gate. This is especially important for FE015/FE026/FE036/FE051/FE060/FE061/FE068 and relevant T tasks. The graph's final setup stage must not create an artificial cycle: FE061 local pilot rehearsal precedes FE075; actual external pilot verification happens within FE075; FE062 is the final handoff after actual results.

Build local adapters for identity, mail, providers and model data. Local identity must exercise real cookie/callback/session contracts, not a production auth bypass or a hardcoded all-powerful user. Production must reject test adapters and synthetic catalogs unless a clearly isolated nonproduction environment is selected. Build pending vendor configuration into ports and validation; do not stop the project because a provider account is unavailable.

Progress reports must identify what was implemented, what was tested, and what remains simulated or externally unverified. Preserve prior evidence and append corrections. Do not declare the product bug-free from a passing suite.

You are implementing Heimdall in this repository. Complete the existing TypeScript backend and the approved client experience using the dependency-based plans.

Do not stop after one task or milestone to ask whether to continue. Continue through all authorized, unblocked work. If a task requires credentials, a product decision or external configuration, record the exact blocker and proceed with independent tasks.

1. Read the authoritative resources

Read:
- AGENTS.md
- CONTEXT.md
- brain.md
- docs/implementation-plan.md
- docs/system-design.md
- docs/decision-answers.md
- docs/v2-backlog.md
- docs/reviews/alignment-code-review-2026-09-22.md
- docs/frontend/README.md
- docs/frontend/implementation-plan.md
- docs/frontend/product-design-and-brand.md
- docs/frontend/backend-readiness.md
- docs/frontend/account-support-api-map.md
- docs/frontend/platform-control-and-activation.md
- design/brand/brand-guide.md
- design/assets-manifest.json
- design/preview.html

Inspect the current code and Git state before editing. Preserve unrelated work. Historical reviews and DONE labels are evidence to investigate, not proof of current correctness.

2. Establish an accurate baseline

Begin with FE002 and reconcile the implementation records.

For each known defect or disputed completion claim:
- Locate the current implementation.
- Determine whether the issue still exists.
- Reproduce it with an appropriate focused check where possible.
- Record whether it is fixed, incomplete, blocked or no longer applicable.
- Correct misleading current-status summaries without deleting historical evidence.

Specifically reconcile T040, T047, T049, T050, T051, T052 and T053.

Create a concise outstanding-work register linking each issue to its owning task, affected files, dependency and acceptance evidence. Avoid duplicate implementations across T and FE tasks.

3. Repair the backend's actual deployed execution path

Prioritize FE011 and FE026 and their prerequisites.

Verify and correct:
- Default process wiring of providers and compatibility configuration.
- Real selected-model, policy, capability, tool and budget propagation.
- Prepared-route token verification and decision binding.
- Durable invocation claims, idempotency and accounting.
- Persistence and read-back for policy/catalog publication.
- Tenant- and policy-filtered model access.
- HTTP, TypeScript SDK and Python SDK response/stream agreement.
- Complete and accurate API operation schemas.
- Failure, cancellation, restart and concurrency behavior.

Test the actual application composition, not only handlers with injected mocks.

Do not mark these tasks DONE while production execution uses synthetic defaults or bypasses the intended controls.

4. Complete the model-data and evaluation workflow

Reconcile T009, T032, T041–T047 against their acceptance criteria.

Build or repair the full workflow:
source ingestion → validation → staged differences → evidence review →
evaluation where required → versioned publication → production ranking.

Use:
- OpenRouter catalog/pricing for available metadata and prices.
- Official provider documentation for declared capabilities and restrictions.
- Reproducible held-out coding evaluations for measured performance.
- Public benchmarks only as supporting evidence.

Remove invented local-model records, unsupported verified-capability claims and placeholder measurements from production paths.

Preserve provenance, model/configuration identity, timestamps, units, uncertainty and evidence freshness. Unknown data remains unknown.

Verify actual stored records and their connection to runtime ranking. Do not treat an ingestion function or evaluation runner as proof that data has been populated or real evaluations have run.

Do not initiate paid evaluations without an authorized budget and configured credentials. Complete keyless tooling and tests while those inputs are unavailable.

5. Build frontend foundations and customer-management services

Follow the FE dependency graph, starting with ready foundation tasks. Numbers are stable identifiers, not a requirement to execute every card numerically.

Approved stack:
- React + TypeScript + Next.js for the frontend.
- Current TypeScript gateway remains the backend during this build.
- Python/FastAPI migration happens only after the existing TS build is complete; do not begin it here.
- Keep the SDK separate and use versioned HTTP contracts.
- Keep business rules and persistence in the gateway modular monolith.

Complete shared contracts, reusable components, typed transport and documentation infrastructure. Use the real asset kit in design/ and its existing tokens/brand guide; do not replace it with placeholders or ask the user to generate images.

Implement the account/control-plane prerequisites:
- Email/password signup and signin plus configured social login.
- Email verification, recovery and session lifecycle.
- Full name, email and password required; company/team, role,
  intended use and short bio optional.
- Identity-provider-owned credentials; Heimdall-owned profiles,
  workspaces, memberships and permissions.
- Applications, scoped keys, policies, model views, tool libraries,
  readiness, activity, usage, limits, audit and privacy controls.

The identity provider has not been selected. Build the standards-based adapter and local test issuer now; collect hosted provider choice/configuration only in FE075. Do not silently purchase or commit to a vendor.

For every interactive control, record its operation/schema,
authorization, persistence owner and integration test.
Never implement a success message for an operation that does not exist.

6. Build the public site, documentation and console

Implement the screens in the frontend plan as their dependencies become ready.

Deliver:
- Landing, product, use-case, model and self-host pages.
- Searchable documentation, accurate API reference and tested
  Python-first examples, with TypeScript and curl alternatives.
- Authentication and guided onboarding.
- Overview, applications, keys, models/report cards/comparison.
- Policies/version history and route preview.
- Tool definitions and selection preview.
- Connection readiness and live playground.
- Request activity/details, usage and limits.
- Integrations, team, account, security and data settings.

Use Requests/Activity rather than introducing formal task management.
Heimdall selects tools; it does not execute them.

Implement loading, empty, error, forbidden, stale and unavailable states,
as well as responsive and accessible behavior.

Clearly distinguish fixture demonstrations from live functionality.

7. Implement mock billing and the complete support workflow

Billing:
- Implement the approved plan, checkout/top-up, payment-history
  and sample-statement experiences.
- Payments are mocked; do not add a payment gateway.
- Do not collect real card/bank details.
- Keep demo balances isolated from real budgets and entitlements.
- Label all simulated financial behavior clearly.

Support:
- Complete FE066–FE068 and their dependencies.
- Persist customer tickets, replies, status changes and audit history.
- Provide a separate platform support inbox with assignment,
  internal notes, unread state and replies.
- Implement durable notification delivery with retries.
- Prevent customer access to internal notes or other tenants' tickets.

The nominated support recipient and initial platform administrator
email is favoursam49@gmail.com.
Keep it in operator configuration, not public frontend code.
An email match alone must not grant administrator privileges.
Provision the verified account through a restricted bootstrap process.

Do not claim emails work until the sender/provider is configured
and delivery has been verified.

8. Complete verification and release readiness

Run checks appropriate to each change, then complete the integrated
acceptance tasks.

Required evidence includes:
- Fresh signup → verification → workspace/application → policy →
  key → actual authorized request → activity/usage.
- Recovery, session expiry, logout and revoked-key rejection.
- Cross-tenant and role isolation.
- Persistent policy changes affecting routing.
- Actual model evidence feeding selection.
- Cancellation, duplicate requests and restart-safe accounting.
- Customer ticket → operator inbox → reply → customer visibility.
- Mock-payment success/failure/duplicate behavior without real
  entitlement changes.
- SDK and documentation examples matching actual server behavior.
- Accessibility, responsive layouts, security and performance.
- Container/deployment rehearsal and rollback where the environment permits.

Complete T047, T040 and other prerequisite acceptance gaps before
T052/T053. Complete the FE release gates before claiming the client
experience is finished.

A passing fixture test does not establish live provider readiness.
A compiled page does not establish an integrated feature.
Do not publish packages, deploy publicly or enable paid services
without the applicable authorization.

9. Maintain progress and continue autonomously

For each task:
- Verify prerequisites.
- Mark IN_PROGRESS when starting.
- Implement and test.
- Mark DONE only when its acceptance criteria pass.
- Update the task card and brain.md together.
- Record changed decisions, reasons, evidence and remaining limits.

Use parallel agents only if the environment permits and their work
can be divided safely. Otherwise execute ready tasks sequentially
without asking for a continuation prompt.

Batch unresolved questions rather than interrupting for routine
implementation choices. Never infer approval from silence.

Stop only when:
- All authorized scope is complete; or
- Every remaining task is genuinely blocked and no independent
  work can proceed.

At handoff, report completed tasks, verification evidence, unresolved
defects, blocked tasks with exact inputs needed, and deferred scope.
Do not report the project complete merely because the checklist
contains historical DONE labels.

## 10. Customer connections and payer separation — required additions

Read FE070 and the platform-control amendment; this supersedes older operator-managed-only credential assumptions.

Implement connection create/list/detail/update/test/rotate/revoke, scoped to tenant/application. Separate provider/model identity from endpoint configuration. Support OpenRouter, native OpenAI and native Anthropic through proper adapters, plus the explicitly supported OpenAI-compatible subset. Preserve streaming, usage, tools, errors, cancellation and unsupported-feature semantics. Test provider switches; do not silently drop incompatible history or fields.

Secrets are write-only, encrypted with authenticated encryption behind a secret-store interface, masked in UI, excluded from logs/cache/export/support and never put in localStorage. Keep production wrapping secrets outside the database. Implement credential versioning, revoke/rotation, audit and authorization. Connection tests explain possible cost and obey the same limits.

Validate custom endpoints against SSRF, redirects and DNS rebinding. Hosted endpoints cannot access loopback, private, link-local or metadata addresses. Self-host/private connections require an explicit separate network policy. Never forward a provider credential to an unvalidated redirected host.

BYOK provider charges remain customer-funded. Platform-funded mode has separate credentials, ledger/payer, entitlement and hard limits, default disabled. Never switch from BYOK to platform funds because a request fails. A demo top-up never changes production entitlement. Classifier/Jev cost has a separate funding identity: customer completion keys do not automatically cover it. Collect the classifier-funding setup at final activation.

## 11. Platform operations dashboard — required additions

Implement FE069–FE074 as real services, migrations, endpoints and screens. Customer workspace administration and platform operations are different permission domains.

Provide operator screens for:
1. Overview: total/active users, tenants/apps, request volume, failure rates, latency, tokens, cost and data freshness.
2. Users: search, verified status, membership context, activation/deactivation and audited permitted actions.
3. Tenants/applications: status, usage, limits, funding mode and authorized management.
4. Registration: invite-only/open toggle and email allowlist add/remove/list.
5. Provider health and connection metadata without plaintext secrets.
6. Model catalog/evidence ingestion status, review and publication controls.
7. Global usage/cost with BYOK/platform/classifier/demo amounts separated.
8. Support ticket inbox with public replies and private internal notes.
9. Feature registry, rule editor, scope targeting, preview, history and rollback.
10. Security/audit and configuration readiness.
11. Final setup/release checklist with evidence and founder approval.

Use actual database-backed projections and meaningful empty/unavailable states. Do not insert fabricated production users or revenue to make charts attractive. Explicit development fixtures are allowed. Paginate lists, bound exports and enforce platform roles at every operation. Support agents do not gain arbitrary platform control.

Registration mode is enforced at verified Heimdall bootstrap, including OAuth callbacks; a user created directly in the IdP cannot bypass admission. Closing signup does not erase users or prevent existing users from login/recovery. Email matching is conservative; do not strip dots or plus suffixes. All registration changes are audited.

## 12. Feature controls throughout the product

Implement a central, versioned registry. Every capability declares flag ID, owner, default, dependencies, scoped rules, API/job/UI enforcement points and tests. Apply it to new and existing product features, not only a few screens. Maintain a coverage matrix and automate registration checks for endpoints/capabilities.

Support platform, region, tenant and user scopes. Any applicable explicit disable wins. A tenant/user enable cannot override a global shutdown. Default-off features require a positive applicable enable and normal authorization/entitlement. Evaluate dependency flags too. Use trusted server identity and region; clients cannot select a user/region to bypass a rule. Machine principals follow their own authenticated scope, not an invented end user.

Enforce before new backend mutations/dispatch and background work. Provide only safe client flag projections for rendering. Cache by trusted context and rule revision; implement bounded propagation and test it across processes. Fail closed for new sensitive/chargeable actions if configuration is unavailable beyond its allowed freshness. Document in-flight behavior on disable and account for uncertain provider charges.

Include global kill switches, scoped disable, effective-rule preview, impact/dependency view, reason/audit, previous versions and rollback in the platform dashboard. Keep restricted audited recovery/control access available to prevent irreversible administrative lockout. Never offer flags that disable tenant isolation or budget integrity.

## 13. Acceptance matrix and deployment rehearsal

For each screen/action, maintain a traceable mapping:
feature flag → route/component → HTTP operation/schema → principal/permission → application use case → persistence/query → migration → test → local/live evidence.
Static content and aggregates need their true source, not an artificial table per page. No success-only form, unimplemented endpoint or in-memory-only production write qualifies as complete.

Extend the earlier acceptance checklist with:
- BYOK connections: create/rotate/revoke, provider conformance, invalid endpoint, secret leakage and cross-tenant access.
- Payer isolation: no accidental platform fallback, no demo credits affecting real budgets.
- Signup modes: allowlisted verified email admitted; unlisted denied; OAuth cannot bypass; open mode works; existing recovery remains available.
- Feature matrix: platform/region/tenant/user deny combinations, direct HTTP bypass, background jobs, stale rules, dependencies and rollback.
- Platform roles: founder/platform/support separation and verified bootstrap.
- USD 2 total allowance: concurrent reservations, retries, process restart, uncertain charges and unknown prices.
- Delivered assets: actual files load, logos use correct theme, icons/social metadata valid, no missing fonts, layout at mobile/tablet/desktop, image alt policy and keyboard focus.

Use real PostgreSQL integration checks where persistence/concurrency matters. Unit mocks alone cannot prove tenant isolation or atomic reservations. Keep CI keyless; paid checks are opt-in and budgeted. Run targeted regression checks for each repair and the relevant integration suites at milestones; record skipped tests and why. Never expose secrets while collecting evidence.

## 14. Final activation is the last user-input task

Do all independent implementation/local verification first. Then generate a single FINAL_ACTIVATION_CHECKLIST.md containing only remaining real setup inputs and exact instructions backed by implemented runtime configuration. Keep an up-to-date .env.example with names/comments only; do not pretend a proposed variable is already read by code.

The final checklist covers:
- Selected OIDC issuer/client/callback setup; Google/GitHub apps; optional Apple disabled.
- Sender/email service, domain and DNS; support recipient already nominated.
- Deployment target, secrets storage and access; project distribution license.
- Initial real models, provider credentials and local endpoint for portability.
- Classifier credentials/funding and USD 2 remaining aggregate budget.
- Retention values, actual legal/privacy materials and launch admission mode.
- Verified founder registration/bootstrap and release approval.

The list itself should contain no secret values. User enters secrets locally or through secret storage. Do not ask for passwords, email codes or recovery codes. All inputs are deferred until this stage unless you can demonstrate that no reasonable local implementation can proceed without one; explain that specific exception and continue everything else.

After configuration, execute live conformance, bounded smoke checks, email verification, database-backed flows, deployment/rollback and any affordable evaluation checks. Reserve worst-case supported cost before paid dispatch. Persist cumulative spending and never reset it silently. With a USD 2 cap, comprehensive quality evidence may remain outstanding: report that honestly, keep live release blocked where required, and request no automatic budget increase. No paid infrastructure or public publication is implied.

FE075 is the last input/activation milestone, not a promise external services will work without testing. FE062 records final evidence afterward. Do not perform the Python migration as a follow-on; it needs its own later scope.

## 15. Continuous execution and final reporting

Start now with read-only baseline inspection, then implement the ready dependency blocks. Do not return only a plan. Do not repeatedly ask the user to continue. Persist across milestones and context compaction using the task cards and brain.md.

Use agents only when allowed by the environment or explicit user instruction; independent tasks can still run sequentially without user nudges. Preserve uncommitted work and avoid destructive Git operations. Do not commit generated caches/secrets/upstream dependency trees.

Each milestone report states: task IDs, changes, actual checks/results, issues discovered, local-versus-live status, and next ready work. Record a decision change with old/new choice, authority, reason and affected tasks. A foundational stack/vendor change requires explicit permission; routine engineering choices do not.

At the end provide:
- Working local start instructions and actual URLs/ports.
- Customer and operator flows implemented, plus asset preview path.
- Test/evidence summary with all skips and limitations.
- Task status reconciliation and outstanding defects by priority.
- Consolidated final activation checklist, only when all independent work is exhausted.
- Actual live results and release blockers if activation was completed.

Finish only when the authorized work is complete or all remaining work is genuinely externally blocked. Never substitute fabricated data, unconditional success, disabled tests or weakened security for completion.
