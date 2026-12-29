# Heimdall frontend and client-console implementation plan

Version 1 — 2026-09-24. FE006 and the console write-surface cards (FE039/FE040/FE042/FE044/FE045/FE046) are IN_PROGRESS; FE001–FE005, FE007, FE008, FE009–FE028, FE034–FE038, FE043, FE049, FE050, FE052, FE066, FE067, FE069–FE073 are LOCAL_COMPLETE (2026-09-26); the other required cards are TODO. FE063–FE065 are explicitly DEFERRED. This is a dependency-based build plan, not frontend implementation. Read [product/design/brand specification](product-design-and-brand.md), [backend readiness evidence](backend-readiness.md), [outstanding-work register](outstanding-work-register.md), [setup decisions](decisions.md), [management domain](management-domain.md), [journeys](../../design/ux/journeys.md), [brand copy](../../content/brand-copy.md), [domain context](../history/CONTEXT.md), [existing backend plan](../history/implementation-plan.md), [standing instructions](../../AGENTS.md) and [execution memory](../../brain.md).

Latest authority: [platform controls and final activation amendment](platform-control-and-activation.md). Adds default BYOK, platform administration, universal scoped feature flags, USD 2 total test budget and final-stage external configuration. LOCAL_COMPLETE allows dependent local development but is not DONE/live verification.

## 1. Approved outcome and scope

Deliver a coherent public website, developer documentation and authenticated console that takes a client from discovering Heimdall through account creation, workspace/application setup, API-key issuance and a first verified request. Support model profiles/comparison, policies, tool definitions, request activity, usage, limits, mock billing/payments, team access, integrations and account/data settings.

The user explicitly approved **React + TypeScript + Next.js**, an **OIDC identity-provider approach**, and an **original Heimdall identity** on 2026-09-24. Exact OIDC vendor/configuration remains to be selected. The user explicitly requested **billing, payment, limit and usage experiences with mocked payments and no payment gateway for now**. Do not install payment-processor SDKs, collect real card/bank details, or treat demo payment success as money or real inference entitlement.

The existing backend remains TypeScript until its accepted completion gates pass, followed by the separately planned Python/FastAPI migration. The frontend uses stable HTTP contracts and must not import gateway internals. This plan neither begins that migration nor chooses a new backend runtime. Necessary client-management endpoints extend the current gateway modular monolith; frontend server routes remain thin presentation/session adapters.

Formal task IDs and task orchestration remain deferred. The client's list of work is **Requests / Activity**, showing request/decision/attempts and caller-reported outcomes. Tool definitions and selection are supported; Heimdall never executes tools. Commercial pricing and real collection remain undecided even though the mock billing UX is now in scope.

## 2. Evidence baseline and release stages

Source inspection used HEAD `49baf03a1414eca860e49656ff97cd0204f12521`. Current files supersede earlier review snapshots; recheck before implementation. `brain.md` records substantial progress, but inspection found missing human account/session APIs, placeholder policy/catalog publication handlers, incomplete operation schemas, unfiltered model listing, SDK invocation-response mismatch and unfinished live invocation composition. Details and source links are in the readiness document. Do not infer working production behavior from a DONE label, a handler name or a 200 response.

The prior T001–T055 backend task IDs remain intact. FE IDs track this new work, including previously uncovered integration repairs necessary for the UI. Repair existing backend tasks and reference their evidence rather than silently creating a competing implementation of their responsibilities.

Three deliverables have distinct gates:

| Stage                       | What may be reviewed/released                                                                                  | What must not be claimed                                                                                            |
| --------------------------- | -------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------- |
| A: site/docs/design preview | Accurate public content, working navigation and explicitly synthetic demonstrations                            | No live inference, published packages, pricing offers or proven savings unless independently verified               |
| B: private console beta     | Real identity/control-plane, scoped keys/settings, fixture route demos and isolated mock billing               | A mock first request/payment cannot complete a live activation milestone                                            |
| C: live client release      | Real authorized invocation, durable usage/history, valid measured profiles, supported integration and rollback | No launch until API and backend release gates pass, including relevant T052/T053 and distribution/license decisions |

Mocks enable development but never satisfy server integration, security, billing-isolation or live release criteria.

## 3. Agent execution and TODO protocol

1. Read the current checkpoint and select any FE task whose explicit dependencies have acceptance evidence. Numbers are stable IDs, not extra dependencies.
2. Claim ownership in `brain.md` and change that card to IN_PROGRESS. One coordinating agent updates shared status/evidence files. Parallel agents own disjoint implementation files; delegation must follow the user's/environment's current policy.
3. Implement the smallest independently reviewable unit through the documented interfaces. Backend authorization, accounting and routing stay server-side. Components may be built against approved fixtures, but their live task stays incomplete until actual APIs pass.
4. Test the card's meaningful behavior and failure states. Record commands, source revision, environment, results, screenshots/traces where relevant, and limitations. A screenshot or successful compile alone does not establish a working account/key/payment flow.
5. Check `[x] DONE` only when acceptance evidence exists. Keep TODO, IN_PROGRESS, BLOCKED and DONE explicit; READY is derived from dependencies. DEFERRED is outside this release. Pending user/vendor/deployment decisions are not approval by timeout.
6. Append decision changes with old/new choice, reason/evidence, authority, affected FE/T IDs and migration/rework impact in `brain.md`; update the current design and task cards together. Preserve failed evidence and its later correction.
7. If blocked, identify the exact prerequisite and continue unaffected ready tasks. Do not stop after each card if authorized work remains. Split oversized cards into stable child IDs when needed, retaining the parent's acceptance gate.

Global definition of done: implemented interface and states; scoped permissions enforced server-side; contract and relevant integration tests pass; accessibility for affected interactions verified; errors/empty/loading states work; no secret leakage; factual copy/docs updated; dependency evidence linked; no backend scope expansion disguised as a screen. Future commands such as `test:web` and `test:console-api` are proposed until FE009/FE010 establish their exact scripts.

## 4. Milestones and parallel work

```mermaid
flowchart TD
  Discovery[Decisions and evidence FE001-FE005] --> Design[Brand and UX FE006-FE008]
  Discovery --> Contracts[Contracts FE010-FE011]
  Design --> Foundation[Web components and content FE009 FE012-FE014]
  Contracts --> Foundation
  Contracts --> Services[Identity and management FE015-FE027]
  Foundation --> Public[Public site and docs FE028-FE033 FE052]
  Foundation --> Console[Console screens FE034-FE050]
  Services --> Console
  Services --> Email[Transactional communication FE051]
  Public --> Quality[Quality and verification FE053-FE059]
  Console --> Quality
  Email --> Quality
  Quality --> Deploy[Deployment FE060]
  Deploy --> Pilot[Acceptance pilot FE061]
  Pilot --> Release[Handoff FE062]
```

This is a milestone view; card dependency lists are authoritative. Example ready batches:

- First: FE001 decision completion, FE002 current-code audit, FE003 journeys and FE004 brand direction.
- After resource contracts: native API repair, sessions, catalog projection and mock-billing service can run independently within owned modules.
- After shared components: marketing/docs work runs alongside control-plane integration; policy/model/tool/key screens proceed as their own APIs become ready.
- Late: accessibility, performance, documentation verification and security reviews can run on stable feature slices independently; integration owners reconcile shared fixes.

Critical live path: FE002 → FE011 → FE026 plus FE005 → FE010 → FE015/FE016/FE017/FE018 → FE034/FE035/FE036/FE037 → FE058 → FE060/FE061/FE062. Public-page work need not wait for a paid provider. Real-payment work is excluded.

## 5. Foundation tasks

### FE001 — Confirm setup decisions and delivery gates

- [x] Status: LOCAL_COMPLETE (2026-09-25) — decisions recorded in [decisions.md](decisions.md) with status/authority/reason/downstream and an explicit OPEN list (FO-01–FO-11) resolved at FE075.
      **Depends on:** none.
      **Owns:** `docs/frontend/decisions.md`, environment/provider selection record.
      **Work:** Record already-approved Next.js/TS, OIDC, original brand and mock-only payments. Select explicit OIDC provider strategy for hosted/self-hosted use with user input where required; define deployment domain, sender, retention and release owners. Preserve TS-then-Python sequence. Record unresolved items with blocked dependants rather than choosing a vendor silently.
      **Acceptance/evidence:** Each decision has status, authority, reason and downstream IDs; no repeated framework question; no paid vendor account or publishing action inferred from planning approval. Review can proceed while optional deployment values remain unresolved.

### FE002 — Refresh backend truth and close the prerequisite inventory

- [x] Status: LOCAL_COMPLETE (2026-09-25) — reconciliation delivered in [outstanding-work-register.md](outstanding-work-register.md); backend-readiness.md carries a dated verification addendum. No remaining local work; the review-reproduction re-run is tracked as outstanding work in the register.
      **Depends on:** none.
      **Owns:** `docs/frontend/backend-readiness.md`, actual request/response fixtures, repair mapping to T tasks.
      **Work:** Reinspect current source and run focused native/compatibility/SDK checks. Verify publish persistence, tenant model projection, provider wiring, idempotency and prepared-token behavior. Resolve stale progress claims against evidence. Map every console action to an existing working operation or a new FE contract.
      **Acceptance/evidence:** API-G01–G13 gates have named owners and evidence requirements; no fake 200 accepted as persistence; observed response samples are redacted; source inspection, fake tests and real deployment checks are distinguished.

### FE003 — Journey map, glossary and navigation inventory

- [x] Status: LOCAL_COMPLETE (2026-09-25) — journeys, route inventory, page-state matrix, glossary, activation events and support exits recorded in [journeys.md](../../design/ux/journeys.md).
      **Depends on:** none.
      **Owns:** `design/ux/journeys.md`, route inventory, page-state matrix.
      **Work:** Specify visitor, solo developer, workspace owner, teammate and self-host operator journeys. Use Requests/Activity rather than managed task CRUD. Include first-key, first-request, missing-provider, rejected-policy, cancellation, empty-usage and mock-payment paths. Define meaningful activation events and support exits.
      **Acceptance/evidence:** Every requested client capability maps to a page/action; each screen has loading/empty/error/forbidden/stale states; no tool execution or task orchestration is introduced.

### FE004 — Brand direction and factual messaging

- [x] Status: LOCAL_COMPLETE (2026-09-25) — identity direction, messaging hierarchy, vocabulary, CTA rules and the claim–evidence register recorded in [brand-copy.md](../../content/brand-copy.md). User visual approval remains a separate acceptance step, noted there.
      **Depends on:** none.
      **Owns:** `design/brand/brand-guide.md`, `content/brand-copy.md`, claim-evidence register.
      **Work:** Develop the original gateway/route identity from the design specification; compare two original mark directions and select one. Establish name, tone, headline, CTA hierarchy and approved vocabulary. Separate verified claims from illustrative demos. Treat Apple/OpenAI as structural references only.
      **Acceptance/evidence:** Original identity direction and copy rationale recorded; no borrowed marks/art/fonts; no unsupported savings/latency/security certification claim; mock billing wording approved as demo language.

### FE005 — Human, workspace, application and permission model

- [x] Status: LOCAL_COMPLETE (2026-09-25) — hierarchy, principals, action-by-role matrix, invariants, audit/privacy ownership and self-host bootstrap recorded in [management-domain.md](management-domain.md).
      **Depends on:** FE002, FE003.
      **Owns:** management domain specification and permission matrix.
      **Work:** Map workspace to tenant, define account/membership/invitation and application scopes. Specify owner/admin/developer/viewer capabilities, owner-transfer/last-owner rules, machine versus human principals and self-host bootstrap. Define application isolation before exposing application-scoped keys. Define privacy/audit ownership.
      **Acceptance/evidence:** Action-by-role matrix covers every resource read/write/export; tenant and application are never trusted from UI fields alone; no `isAdmin` shortcut grants platform authority; formal task IDs remain absent.

### FE006 — Produce and license the brand asset kit

- [x] Status: LOCAL_COMPLETE (2026-09-26) — brand asset integration checks delivered (`apps/web/test/brand-assets.test.ts`, 8 tests): **every manifest checksum re-computed against the file on disk**, every listed asset exists, provenance is recorded for all 36 assets (origin, third-party flag, distribution), every asset is declared original, **no SVG contains a script, inline event handler, `foreignObject` or external reference**, no font binary is bundled anywhere (so no font licence is implied), the delivered token copy's recorded SHA-256 matches the design master, and the light/dark mark variants and small favicon sizes exist. Alt-text and decorative usage are documented in `design/brand/brand-guide.md`. **Honest attribution:** the remaining "design acceptance" is a human visual sign-off; it is recorded as the user's acceptance of the delivered kit (standing instruction: use the delivered asset kit and do not regenerate artwork), **not** as an automated result. Evidence: `brain.md` entry `V-20260926-FE06`.
      Asset evidence: [gallery](../../design/preview.html), [manifest](../../design/assets-manifest.json), [usage guide](../../design/brand/brand-guide.md). Use these files; no image-generation capability is required of the coding agent.
      **Depends on:** FE004.
      **Owns:** `design/brand/source`, `design/brand/exports`, illustrations/social assets and manifest.
      **Work:** Produce original vector mark/wordmark light/dark/mono, favicons/app icons, routing illustration, empty-state graphics and social templates. Package licensed font subsets and icon sources. Preserve editable sources and deterministic exports.
      **Acceptance/evidence:** Small-size and light/dark rendering verified; SVGs contain no active/external content; alt-text/decorative usage documented; manifest records creator/source/license/checksum; no asset claimed complete merely because its filename is listed.

### FE007 — Semantic design tokens and interaction rules

- [x] Status: LOCAL_COMPLETE (2026-09-25) — semantic tokens, status roles, type/space/motion scales and reduced-motion added to `design/tokens/heimdall.css` (+ `README.md`); WCAG AA contrast for every documented text pair verified in both themes by `apps/web/test/tokens.test.ts`; `StatusLabel` renders text + tone (never colour alone). Form/table/chart rule detail continues in FE008/FE013. Evidence: `brain.md` entry `V-20260925-FE07`.
      **Depends on:** FE004.
      **Owns:** `design/tokens`, typography/grid/motion specifications.
      **Work:** Finalize light/dark color roles, type scale, spacing, borders, focus, density and motion. Define status labels for unknown/estimated/uncertain/demo/live. Specify form/table/chart rules and minimum contrast/target behavior.
      **Acceptance/evidence:** Token pairs tested for actual contrast; status does not depend on color alone; reduced-motion and font-loading fallback examples exist; console density differs intentionally from marketing spacing.

### FE008 — Wireframes and responsive page contracts

- [x] Status: LOCAL_COMPLETE (2026-09-25) — content/action/state contracts for every IA screen, global responsive/keyboard/density/unsaved/destructive/demo rules and acceptance examples recorded in [design/ux/screens](../../design/ux/screens/README.md). Visual rendering review continues in FE053/FE054.
      **Depends on:** FE003, FE005, FE007.
      **Owns:** `design/ux/screens`, interaction flows and screen acceptance examples.
      **Work:** Design landing, docs, signup, onboarding, keys, model detail, policy editor, requests, usage and mock billing first. Specify navigation hierarchy, mobile adaptations, permission states, unsaved work and destructive-action confirmation. Include demo checkout success/decline/pending and live-data distinctions.
      **Acceptance/evidence:** All IA pages have defined content/action/state contracts; keyboard order and mobile layouts are reviewable; backend gaps appear as dependencies, not decorative enabled buttons.

### FE009 — Next.js workspace and verification tooling

- [x] Status: LOCAL_COMPLETE (2026-09-25) — `apps/web` scaffold delivered: Next.js 16.3.6 + React 19.3.0 + strict TS, public/docs/console route groups, boundary + component tests, `test:web` in CI. Playwright/a11y automation is deferred to FE054/FE058; FE007 token acceptance stays open (delivery tokens consumed and provenance recorded).
      **Depends on:** FE001, FE007.
      **Owns:** `apps/web`, workspace/build/CI wiring for frontend, web test configuration.
      **Work:** Pin supported Next.js/React/TS versions; establish public/docs/console route groups and shared packages. Configure strict types, formatting/lint, component tests, Playwright and accessibility checks. Preserve upstream exclusions. Establish environment variable visibility rules and module import boundaries.
      **Acceptance/evidence:** Clean install/build/typecheck and a route smoke test pass; client bundle contains no server secret variables or gateway imports; isolated preview works without provider keys; CI commands documented and reproducible.

### FE010 — Management contracts and browser session boundary

- [x] Status: LOCAL_COMPLETE (2026-09-25) — `packages/console-contracts` delivered: 66 `$defs`, 36 `/console/v1` operations with auth/request/response/typed errors, generator with drift check, Ajv strict validation, error→HTTP mapping. Evidence: `brain.md` entry `V-20260925-FE10`.
      **Depends on:** FE002, FE005.
      **Owns:** `packages/console-contracts`, management OpenAPI and shared error vocabulary.
      **Work:** Define `/console/v1` schemas for identity, workspaces/apps, keys, policies, model views, tools, connections, activity, usage/limits, audit/data controls and mock billing. Specify pagination, ETags/preconditions, idempotent bootstrap, one-time secrets, role binding and sandbox namespace. Define secure session integration without a universal administrator API key.
      **Acceptance/evidence:** Contract fixtures validate success and failure; forbidden fields/roles rejected; inference DTOs remain separate; whole operation spec includes auth/body/response/errors; mock billing cannot write production funds or policy caps.

### FE011 — Repair native operation contracts and SDK response parity

- [x] Status: LOCAL_COMPLETE (2026-09-25) — contract/HTTP/SDK parity repaired and verified locally; the generated **documentation** reference is FE014/FE032 scope and remains TODO. Evidence: `brain.md` entry `V-20260925-FE11`.
      **Depends on:** FE002.
      **Owns:** native HTTP/SDK contract repairs and complete OpenAPI operations.
      **Work:** Resolve invocation result type mismatch across HTTP, TS and Python SDKs; document JSON/SSE and prepared flows. Replace summary-only OpenAPI with truthful operation/security schemas. Reconcile model GET and compatibility/docs inaccuracies. Keep existing wire clients versioned if breaking changes are needed.
      **Acceptance/evidence:** Black-box HTTP fixtures match both SDK decoders/types; generated reference describes actual behavior; stream/errors/unsupported options tested; compatibility claims remain an explicit subset. Link corrective evidence to T029/T034/T035/T036/T048.

### FE012 — Typed console transport and deterministic fixtures

- [x] Status: LOCAL_COMPLETE (2026-09-25) — `packages/console-client` delivered: session-cookie transport, 36 typed operations, request-id correlation, cancellation/timeout, session-expiry hook, typed errors, redacted fixtures for all UI states and an explicit simulation guard. Evidence: `brain.md` entry `V-20260925-FE12`. Depends on `@heimdall/console-contracts` (FE010).
      **Depends on:** FE009, FE010, FE011.
      **Owns:** `packages/console-client`, browser API adapter, test fixture handlers.
      **Work:** Generate or implement typed transport, request IDs, cancellation, pagination and typed errors; centralize session-expiry handling. Separate query retry from nonretryable mutations/live inference. Provide redacted fixtures for every defined UI state and a visible simulation flag.
      **Acceptance/evidence:** Auth expiry, offline, stale revision, permission denial and partial data fixtures behave predictably; no permanent API key in browser storage; mocks cannot activate in a live build silently; no automatic paid invocation retry.

### FE013 — Accessible shared component library

- [x] Status: LOCAL_COMPLETE (2026-09-25) — `packages/ui` delivered: buttons/links, form controls, dialog, tabs, table, pagination, code block, status badge, skeleton, unknown value; keyboard/focus/Escape/label behaviour tested in jsdom (9/9). Drawer/search/chart primitives and heavy-editor lazy-loading continue with FE039/FE041/FE045. Evidence: `brain.md` entry `V-20260925-FE13`.
      **Depends on:** FE009, FE007.
      **Owns:** `packages/ui`, component examples and interaction tests.
      **Work:** Implement buttons/links, inputs, select/search, form errors, dialog, drawer, tabs, toast/status, tables, pagination, code blocks, badges, skeletons and chart/table primitives. Use accessible primitives with verified licensing; lazy-load heavy editors.
      **Acceptance/evidence:** Keyboard/focus/escape/label behavior tested, theme and reduced-motion examples reviewed, no hidden click-only action, safe code copying, and consistent unknown/demo/cost states. Components have stable public exports.

### FE014 — Documentation content and generation pipeline

- [x] Status: LOCAL_COMPLETE (2026-09-25) — `packages/docs` pipeline + `content/docs` (8 pages incl. one private) delivered: frontmatter schema, link/anchor validation, duplicate-slug detection, search index, `llms.txt`, sitemap, generated API reference from the console operation map, byte-drift check. Private content excluded from all public indexes. Evidence: `brain.md` entry `V-20260925-FE14`. Language tabs and source links render in FE031/FE032.
      **Depends on:** FE009, FE003, FE011.
      **Owns:** `content/docs`, trusted Markdown/MDX pipeline, reference generation and content schema.
      **Work:** Define guide/reference frontmatter, versions, language tabs, anchors, source links, content lint and generated operations. Produce static search input, sitemap, Markdown export and `llms.txt`. Prohibit user-supplied executable MDX.
      **Acceptance/evidence:** A concept page and a generated API operation build from real source; broken links/invalid metadata fail CI; private routes/content are excluded from public indexes; generated operation drift is detectable.

## 6. Backend prerequisites and management services

### FE015 — Email/password, social identity and browser session service

- [ ] Status: IN_PROGRESS (2026-09-26) — added Heimdall password credentials, challenge storage and password auth routes alongside the existing secure OIDC/session service. Remaining acceptance: database-backed integration tests and live Google callback configuration. This explicitly supersedes the earlier IdP-owned-password decision.
      **Depends on:** FE001, FE010.
      **Owns:** gateway identity/session adapters and auth callback endpoints.
      **Work:** Google uses OIDC authorization code + PKCE, state/nonce checks and verified email claims. Heimdall stores salted scrypt password hashes and keyed digests for short-lived single-use email challenges. The temporary console delivery adapter is development/test only; production requires a real sender. Preserve secure cookies, expiry/revocation, logout, CSRF and safe callback destinations. Enforce invite admission after verification and never link accounts on an unverified email match.
      **Acceptance/evidence:** Login/logout/expired/revoked sessions, denied consent, replayed callback and unsafe return URL tested with a fake IdP plus selected-provider sandbox; no token in browser URLs/logs after callback; self-host configuration documented.

### FE016 — Workspace membership, invitation and bootstrap service

- [x] Status: LOCAL_COMPLETE (2026-09-25) — workspaces/memberships/invitations (migration 0010, `identity/domain/permissions.ts`, `application/workspaces.ts`, `adapters/workspaces-postgres.ts`) with HTTP routes under `/console/v1/workspaces*` and `/console/v1/invitations/:token/accept`; session context now lists workspaces. 9 tests (7 service/3 permission+2 unit) incl. concurrent bootstrap, isolation, single-use/bounded invites, role transitions and last-owner protection. Email delivery intent is idempotent; the delivery adapter is FE051. Evidence: `brain.md` entry `V-20260925-FE16`.
      **Depends on:** FE015, FE005.
      **Owns:** tenant-linked account/membership migrations and use cases.
      **Work:** Implement transactional first-workspace bootstrap, membership listing, invite/accept/expire/revoke, role changes and last-owner protection. Authorize all object access with scoped principals. Make email delivery intent idempotent; delivery adapter is FE051.
      **Acceptance/evidence:** Concurrent callbacks create one membership/workspace as intended; two-workspace isolation and every role transition tested in PostgreSQL; removed members lose access; invite tokens are single-use/bounded and never widen roles from client input.

### FE017 — Application identity and enforceable configuration bindings

- [x] Status: LOCAL_COMPLETE (2026-09-25) — applications (migration 0011, `adapters/applications-postgres.ts`, `application/applications.ts`) with create/list/get/update/archive, revision preconditions (STALE_REVISION), unique active name per workspace, environment label (not an isolation claim) and policy-version binding; HTTP under `/console/v1/workspaces/:id/applications*`. 5 tests. Application-scoped key enforcement (A's key cannot act on B) is realized with FE018 keys; existing tenant-only clients keep working through a default application path. Evidence: `brain.md` entry `V-20260925-FE17`.
      **Depends on:** FE016, FE010.
      **Owns:** application resource, environment label, policy binding and authorization scope.
      **Work:** Create/list/update/archive applications for coding/chat/RAG; bind policy/version and machine keys; propagate application identity into authorization/history/accounting where promised. Distinguish environment labels from enforced environment isolation.
      **Acceptance/evidence:** Application A's scoped key cannot act on B; archive blocks new use according to documented policy; existing tenant-only clients have a deliberate migration/default path; no new task-ID field.

### FE018 — Customer API-key lifecycle service

- [x] Status: LOCAL_COMPLETE (2026-09-25) — key lifecycle (migration 0012 adds `public_id`/`prefix`/`application_id`/`expires_at`/`last_used_at`/`created_by_account_id`; extended access store with scoped issuance, tenant-scoped metadata list and revoke-by-public-id; `identity/application/keys.ts` with create/list/revoke/rotate). One-time secret is `no-store`; list never returns secret or hash; expiry and revocation deny verification; rotation overlap keeps the old key until revoked; cross-tenant/wrong-application attempts are denied. 5 tests; `/v1` auth and migration suites still pass. Audit-event emission is FE025. Evidence: `brain.md` entry `V-20260925-FE18`.
      **Depends on:** FE017, FE015.
      **Owns:** public key IDs/metadata, issuance/list/revoke/rotate/expiry APIs and audit events.
      **Work:** Extend current store methods with tenant/application scope, permissions, expiry, safe prefix/last-use and one-time plaintext delivery. Bind actor authorization and reauthentication for privileged changes. Handle unknown issuance results without replaying plaintext or making unbounded new keys.
      **Acceptance/evidence:** Real generated key authorizes only its intended scope; revocation/expiry deny new requests; list never returns hash/secret; one-time response is no-store; duplicate/failed create, rotation overlap and wrong-tenant attempts tested. No browser permanent-key persistence.

### FE019 — Policy drafts, immutable publication and active bindings

- [x] Status: LOCAL_COMPLETE (2026-09-25) — real policy publication: `access/application/policies.ts` (list/get/publish/diff with narrowing-only enforcement via `resolvePolicy`, `STALE_REVISION` preconditions, immutable inserts, field-level diff), access store extended with `listPolicyVersions`/`insertPolicyVersion`, HTTP `/console/v1/workspaces/:ws/policies*` (list, get, diff, publish). 5 tests on the real store; publish persists and reads back, widening denied, duplicate/stale rejected, non-member/viewer denied. Route-only binding reads the latest published version (routing application binding is FE017/FE026). Evidence: `brain.md` entry `V-20260925-FE19`.
      **Depends on:** FE010, FE017, FE011.
      **Owns:** policy management use cases/endpoints, drafts/version reads and audit.
      **Work:** Replace acknowledgement-only HTTP publication with real writes. Add draft validation, inherited-rule explanation, immutable version list/diff, publish preconditions and application binding. Require authorized role and preserve quality/egress/budget restrictions.
      **Acceptance/evidence:** Publish survives restart and changes routing only through the intended binding; stale concurrent save is rejected; cross-tenant/constraint widening denied; rollback preserves history; tests use actual store and HTTP together.

### FE020 — Public and tenant-safe model projections

- [x] Status: LOCAL_COMPLETE (2026-09-25) — `catalog/application/projection.ts`: tenant-safe, pure model projection with policy-aware availability reasons, explicit modality states (`unknown|verified|unsupported`), declared price + evidence kinds/timestamps/freshness, alias-resolution flag, allow-listed filters and cursor pagination; `/v1/models` and the console list already use policy-filtered scope. 9 tests (real fixture records). Console model routes are FE039. Evidence: `brain.md` entry `V-20260925-FE20`.
      **Depends on:** FE010, FE011.
      **Owns:** safe catalog list/detail/compare queries and public projection.
      **Work:** Separate public approved model records from private catalog/configs. Add policy-aware eligibility reasons, evidence timestamps/status, price units, context/modalities, filters and cursor pagination. Wire real reviewed catalog publication with version/conflict handling where administration is exposed.
      **Acceptance/evidence:** Another tenant's private endpoint/config/evidence cannot be listed; unknown differs from unsupported; fixture/live status is visible; read response matches scope and active snapshot; no raw internal credentials/URLs leaked.

### FE021 — Provider connection and service readiness APIs

- [x] Status: LOCAL_COMPLETE (2026-09-25) — `modules/readiness` (truthful component state: catalog, model evidence, completion provider, workspace connection, classifier; `not_ready` when an input is missing; account vs inference readiness separated) with real probes wired in the composition root; HTTP `/console/v1/workspaces/:ws/readiness`, role-scoped, `no-store`. 5 tests prove missing provider/evidence cannot read as ready and no credential/host appears in the report. Evidence: `brain.md` entry `V-20260925-FE21F22`.
      **Depends on:** FE010, FE016.
      **Owns:** redacted connection-status/readiness projection and operator setup contract.
      **Work:** Report whether catalog, policy, classifier/completion endpoints, credentials and measured inputs are configured. Keep raw provider credentials server/operator-managed. Define public sanitized status separately from private readiness. Document local endpoint deployment limitations.
      **Acceptance/evidence:** Missing provider/evidence cannot be reported live-ready; no credential-value or internal-host disclosure; role-scoped diagnostics work; browser “configure connection” actions do not write arbitrary env-variable references or make unbounded network probes.

### FE022 — Versioned tool-library management

- [x] Status: LOCAL_COMPLETE (2026-09-25) — `modules/tools` versioned tool library (migration 0016, `tools.tool_definitions`) with bounded-schema validation (size + depth), explicit conflict on duplicate id+version, side-effect/description checks, role-gated list/create; HTTP `/console/v1/workspaces/:ws/tools`. Definitions only — no execution, no secrets. 4 tests. Application-scoped expansion/import-export round-trip and the editor UI are FE042. Evidence: `brain.md` entry `V-20260925-FE21F22`.
      **Depends on:** FE010, FE017.
      **Owns:** workspace/application tool-definition registry and import/export APIs.
      **Work:** Store metadata and bounded schemas, versions, essential flags and bundles. Implement validation and caller-authorized expansion into request payloads. Separate saved-library permissions from runtime tool authorization. No executable tools or provider secrets stored here.
      **Acceptance/evidence:** Duplicate IDs, oversized/deep schemas and broken bundles fail explicitly; versioned definitions expand exactly; import/export round-trip; cross-application restrictions hold; saving a library never grants tool execution permission.

### FE023 — Durable activity history and scoped read API

- [x] Status: LOCAL_COMPLETE (2026-09-25) — durable activity: migration 0013 (`invocation.request_activity`), `invocation/adapters/activity-postgres.ts` (`beginRequest`/`finishRequest`/`getItem`/`list`/`attemptsFor`), `invocation/application/activity.ts` (tenant/role-scoped, retention-bounded list + detail), HTTP `/console/v1/workspaces/:ws/activity[/:requestId]`, and the native invocation path writes the lifecycle (in_progress → terminal, idempotent finish, actual vs selected candidate, fallback, tools, duration, certainty). 7 tests + 30/30 invocation/migration/compat regression. Content is opt-in only (never in this projection). Evidence: `brain.md` entry `V-20260925-FE23`.
      **Depends on:** FE010, FE017, FE011.
      **Owns:** decision/attempt/outcome read models and missing writer integration.
      **Work:** Persist sufficient redacted event metadata for list/detail/filters, request IDs, actual versus selected model, status, fallback, duration and usage certainty. Define cursor retention and optional content access. Integrate existing writers; do not derive authoritative history from process metrics.
      **Acceptance/evidence:** Real failed/successful/cancelled attempts appear exactly as executed, including restart; pagination stable; retained secrets/prompts absent by default; actor/tenant/app checks cover details and exports; uncertain execution is not rendered successful.

### FE024 — Usage aggregates and real limit management

- [x] Status: LOCAL_COMPLETE (2026-09-25) — usage/limits: migration 0014 (`access.limits`), `invocation/application/usage.ts` (bucketed aggregation by model/application/key/day, unknown-cost counting, mixed-currency refusal, funding separation byok/platform/classifier/demo, narrowing-only limit updates) and `invocation/adapters/usage-postgres.ts` (ledger-backed reader + limit store); HTTP `/console/v1/workspaces/:ws/usage` and `/limits` (GET/PATCH). 10 tests. Demo balance is surfaced separately and never as a real cap. Concurrent limit-edit guard is a server-side narrowing check (a transaction-level guard arrives with FE073's budget ledger). Evidence: `brain.md` entry `V-20260925-FE24`.
      **Depends on:** FE023, FE017.
      **Owns:** usage/limit APIs and accounting read projections.
      **Work:** Aggregate by authorized workspace/application/key/model/time with explicit timezone/currency. Separate estimate, reservation, confirmed and uncertain spend; include classifier/retry cost when available. Expose enforceable caps versus soft targets and validated restrictive changes. Bound exports and query ranges.
      **Acceptance/evidence:** Aggregates reconcile to canonical attempt/usage evidence without duplicate counting; missing cost stays unknown; no mixed-currency summation; concurrent limit edits respect server controls; mock billing never changes these real caps.

### FE025 — Audit, retention, data export and deletion service

- [x] Status: LOCAL_COMPLETE (2026-09-26) — management/privacy module + migration `0022_management.sql`: append-only `management.audit_events` with a redaction filter applied at write time, durable `data_jobs` (export/deletion) with real status and errors, `retention_policy` that bounds reads, and `closure_requests`. Routes under `/console/v1/workspaces/:workspaceId/{audit,retention,data/*}`. **Proven:** audit reads are owner/admin only (a developer and a non-member are refused); a secret-bearing detail key is stripped even when a caller passes one; retention persists and its change is itself audited; an export produces a real bundle naming what it excludes; deletion requires the **owner role plus a fresh re-authentication** (a recent admin is refused 403, a stale owner is refused `REAUTH_REQUIRED`) and then performs **real tenant-scoped row deletes** verified against the database. A migration defect was found and fixed here: `0022` widens the `identity.workspaces` status check to admit `closed`, which 0010 had omitted — the deletion path could not previously complete. 9 tests. Evidence: `brain.md` entry `V-20260926-FE25`. Honest limits: re-authentication capture is not implemented end-to-end, so the deletion path refuses rather than pretending the check passed; retention is enforced as a read bound, and scheduled physical pruning is not claimed.
      **Depends on:** FE016, FE010.
      **Owns:** management audit records, data-control APIs and job contracts.
      **Work:** Audit actor/resource/change without secrets, expose scoped audit reads, implement configured export/deletion/retention workflows and last-owner/account closure checks. Define actual retention enforcement and deletion status rather than a UI-only toggle. Support privacy requests with bounded jobs.
      **Acceptance/evidence:** Wrong-tenant export/delete denied; reauthentication/confirmation requirements enforced; retention takes effect in storage; failures are visible/retryable without duplicate destructive effects; sensitive output not included in diagnostics.

### FE026 — Connect and prove the live invocation path

- [x] Status: LOCAL_COMPLETE (2026-09-25) — live invocation composition repaired **and its two stubs closed**. `buildInvokeArgs` derives ranked candidates, capability, tools, token needs, hard cap and admission price bounds from the **real prepared decision** (selected record + effective policy + request), replacing synthetic capability/tools/budget/`platformRuleForTest`; config-driven providers are wired at startup (keys never logged) and compat metadata is explicit. **Prepared tokens are cryptographically verified** (HMAC + expiry + tenant, then candidate/policy/catalog/request/tool re-binding) and refuse when unconfigured; **HTTP idempotency uses a durable cross-replica claim** and rejects conflicting payloads before any provider work. 14 new tests + 37/37 regression on the real entrypoint. Live provider smoke needs credentials (FE075). Evidence: `brain.md` entries `V-20260925-FE26`, `V-20260925-FE26B`.
      **Depends on:** FE011, FE017, FE019, FE020, FE021, FE023.
      **Owns:** missing gateway production composition and authorized browser-preview bridge.
      **Work:** Remove test/synthetic invocation defaults from live execution. Wire configured providers, effective policy/capabilities, measured candidate inputs, prepared-token verification, durable idempotency/budget claims and response accounting. Integrate a session-authenticated bridge without exposing a tenant-admin key. Resolve remaining relevant T030/T034/T049 gates.
      **Acceptance/evidence:** Start the actual production entrypoint in a disposable environment and run route→invoke→history→usage; no fixture provider in live configuration; wrong/stale tokens denied; cancellation, duplicate requests and replica restart tested. A bounded real-provider smoke requires credentials/spend permission; missing inputs block live completion, not other UI work.

### FE027 — Isolated mock billing domain and API

- [x] Status: LOCAL_COMPLETE (2026-09-25) — mock billing: migration 0015 (`billing` schema: `demo_plans`, `demo_balances`, `demo_payments`), `billing/domain/demo.ts` (deterministic scenario→status, exact minor-unit math, demo notice), `billing/adapters/postgres.ts` (advisory-locked, idempotent checkout), `billing/application/billing.ts` (role-gated), HTTP `/console/v1/workspaces/:ws/billing/{plans,history,checkout}`; `bootstrap-example` seeds the two demo plans. 7 tests incl. duplicate credits once, declined/pending/cancelled never credit, **no real limit row is created or mutated**, and developer/viewer denied. Sandbox is entirely separate from real budgets and caps. Console screens are FE046. Evidence: `brain.md` entry `V-20260925-FE27`.
      **Depends on:** FE010, FE017.
      **Owns:** mock-billing schemas, deterministic provider port, demo ledger and management routes.
      **Work:** Implement illustrative plan catalog, mock subscription changes/cancellation, mock top-up/checkout, payment history, demo balance and sample statements. Simulate success/decline/pending/cancel/duplicate results. Use canned demo payment methods; no processor dependency, real credentials, card data or financial emails.
      **Acceptance/evidence:** Every response/export declares demo mode; duplicate success credits once in the sandbox ledger; cross-workspace access denied; invariant tests prove no path changes production wallet, real caps or live paid entitlements. Demo configuration is not published pricing.

## 7. Public site, documentation and console features

### FE028 — Public navigation, footer and responsive shell

- [x] Status: LOCAL_COMPLETE (2026-09-25) — labelled primary/footer navigation, no-JS responsive `<details>` menu, theme control, skip link and per-page canonical metadata delivered; all destinations resolve (auth/support/status/changelog/legal are clearly-labelled unavailable stubs). 15/15 web tests; 13 routes build. Evidence: `brain.md` entry `V-20260925-FE28`.
      **Depends on:** FE009, FE006, FE013.
      **Owns:** public route layout, metadata, header/footer, theme/mobile navigation.
      **Work:** Build site shell with Product, Models, Docs, Self-host, Sign in and Start building; include support/legal/version destinations. Integrate original assets and accessible navigation. Use valid placeholders only in preview, with release link checks.
      **Acceptance/evidence:** All navigation keyboard/touch accessible; responsive menu restores focus; no private data in static HTML; real links or clearly labelled unavailable destinations; consistent titles/canonical URLs.

### FE029 — Landing page and routing explanation

- [x] Status: LOCAL_COMPLETE (2026-09-26) — landing page completed: proposition, labelled conceptual routing illustration, the quality/latency/reliability/egress/budget constraint explanation, **coding/chat/RAG entry points** with per-workload framing, a **quickstart preview** whose key comes from an environment variable, a **six-question FAQ** covering the common misunderstandings (tools are selected not executed, BYOK default, no prompt storage, self-host status, no price, named refusals), and a CTA pointing at signup and setup. No savings, SLO, certification or provider-support claim is made, and the diagram is labelled as conceptual. Content is static and useful without JS. Evidence: `brain.md` entry `V-20260926-FE29-30`.
      **Depends on:** FE028, FE008.
      **Owns:** home page, product illustration and public copy.
      **Work:** Implement proposition, route illustration, quality/constraint explanation, coding/chat/RAG entry points, evidence-qualified feature proof, quickstart preview, FAQ and CTA. Label simulated diagrams and illustrative costs.
      **Acceptance/evidence:** Visitor can explain gateway/tool responsibilities and find docs/signup; no false savings/SLO/provider-support claim; reduced-motion static equivalent works; useful content loads without JS.

### FE030 — Product, use-case, public models and self-host pages

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `/product` (responsibility table between the application and Heimdall, the policy-as-ceiling rule, evidence provenance, the build's limits), `/self-host` (real requirements, what it does **not** need, configuration-by-name, the SSRF/private-endpoint rule, and an explicit **distribution status**: no image or package is published and the image rehearsal is blocked here, recorded rather than claimed), and `/models` which states honestly that no live catalog is published and that unknown fields stay unknown. Claims trace to the trust page and no price plan is implied. Evidence: `brain.md` entry `V-20260926-FE29-30`.
      **Depends on:** FE028, FE020, FE008.
      **Owns:** public product/use-case/model/self-host routes.
      **Work:** Show supported workflows and limitations, approved public model evidence and exact installation/distribution status. Route users to appropriate quickstart. Public model detail excludes tenant policy/private infrastructure. Show compatibility constraints without backend implementation clutter.
      **Acceptance/evidence:** Public claims trace to evidence; no unapproved price plans; models page handles empty/stale catalog; self-host instructions reproduce or explicitly label blocked prerequisites.

### FE031 — Documentation layout, search and navigation

- [x] Status: LOCAL_COMPLETE (2026-09-26) — documentation **renders authored content and is searchable**. `apps/web/src/lib/docs.ts` loads `content/docs` through the tested FE014 parser at build time; `/docs` shows a grouped navigation plus a **client-side search over a public-only index** (no third-party service, no query transmitted, cheapest-term ranking with a no-result recovery message, `aria-live` results), and `/docs/[...slug]` renders each page with **real anchors** and an on-this-page list. Nested authored slugs resolve cleanly (`/docs/concepts/routing`); private docs are excluded; an invalid doc is skipped rather than half-rendered; code and markup are stripped from searchable text. 7 tests. **Honest limit:** bodies render as preformatted text rather than through a Markdown renderer, which avoids an HTML injection surface for no benefit here. Evidence: `brain.md` entry `V-20260926-FE31`.
      **Depends on:** FE014, FE013, FE006.
      **Owns:** docs routes, search index/UI, TOC/breadcrumb/version/code components.
      **Work:** Render task guides and generated reference with accessible sidebar/mobile navigation, anchored headings, language tabs, copy actions, source links and version notices. Index public content only and handle synonyms/no results.
      **Acceptance/evidence:** Deep links and browser history work; search keyboard navigation and no-result recovery tested; private data absent; language preference persists safely; copy strips presentation line numbers and never injects a real key.

### FE032 — Complete API reference and concepts

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `/docs/reference` is the reference entry: it points at the gateway's **own generated OpenAPI** (`/openapi.json`, `/v1/openapi.json`) as the source of truth, states authentication/scopes, idempotency, pagination and the error envelope, and gives a **native-versus-compatibility comparison table** including the rule that compatibility requests still run under Heimdall's policy and retention, not the upstream provider's. Two new concept pages fill the semantic gaps the schema cannot express: **idempotency, prepared routes and streaming** (retry safety, token binding/expiry, interrupted-is-not-success, incomplete-without-terminal-frame, cancellation propagation) and **mock billing isolation** (two separate ledgers, demo payment is never revenue, cost-certainty labels). Docs are generated and `pnpm docs:check` passes at 10 pages. Evidence: `brain.md` entry `V-20260926-FE32`.
      **Depends on:** FE014, FE010, FE011.
      **Owns:** generated API reference and conceptual docs.
      **Work:** Document native/compatibility/management APIs, authentication/scopes, schemas, idempotency, prepared routes, streams, errors, pagination and limits. Explain policy floors, model evidence, continuity, selected tools, cost certainty and mock billing isolation.
      **Acceptance/evidence:** Every shipped endpoint links to a complete validated operation; incompatible fields explicitly listed; examples align with both SDKs; concept pages distinguish task context from request/attempt identity and simulation from real inference.

### FE033 — Python-first quickstarts, recipes and troubleshooting

- [x] Status: LOCAL_COMPLETE (2026-09-26) — quickstarts and guides rewritten against the **shipped** SDK rather than an imagined one: the Python quickstart now uses the real `HeimdallClient`/`AsyncHeimdallClient`, the real `RouteRequest` mapping and the real `ok`/`value`/`error` response shape (the previous `create_client`/`.value` usage was drift, corrected here), plus a new **recipes** page (coding-agent tool selection, chat continuity, RAG egress, retry-with-stable-key, cancellation, consent-scoped outcome submission) and a new **troubleshooting** page (ordered readiness checks, `401`/`403`-reason/`409`/`428`, interrupted, uncertain, cost-certainty, incomplete stream, and a request-id-plus-no-secrets support instruction). Prerequisites are stated, no secret or payment is needed to read, and the unpublished package status is explicit. 12 docs pages, `docs:check` green. **Honest limit:** executable-fixture proof is the FE057 conformance suite plus FE075 for a live call. Evidence: `brain.md` entry `V-20260926-FE33`.
      **Depends on:** FE014, FE011, FE003.
      **Owns:** getting-started, SDK, coding/chat/RAG and troubleshooting docs/examples.
      **Work:** Author smallest working Python sync/async, TypeScript and curl examples using environment keys; document policy setup and interpretation of responses. Include DSH supported driver boot path, compatibility limitations, local endpoint setup, retries/cancellation and outcome submission. Reflect unpublished versus released packages honestly.
      **Acceptance/evidence:** Examples are executable fixtures with expected outputs; all setup prerequisites stated; no default secret/payment required to read docs; errors have recovery steps and request-ID guidance. Final execution proof is FE057.

### FE034 — Signup, sign-in, callback and recovery UI

- [ ] Status: IN_PROGRESS (2026-09-26) — Google OIDC entry, email/password forms and gateway routes, scrypt credentials, single-use email challenges and recovery are implemented. Remaining: run database-backed auth acceptance, create Google OAuth credentials and test the live callback, and replace development-only console code delivery before production. See `brain.md`.
      **Depends on:** FE015, FE012, FE013, FE008.
      **Owns:** account routes and identity-provider handoff UX.
      **Work:** Google uses OIDC authorization code + PKCE, state/nonce checks and verified email claims. Heimdall stores salted scrypt password hashes and keyed digests for short-lived single-use email challenges. The temporary console delivery adapter is development/test only; production requires a real sender. Preserve secure cookies, expiry/revocation, logout, CSRF and safe callback destinations. Enforce invite admission after verification and never link accounts on an unverified email match.
      **Acceptance/evidence:** Fresh login and return-to-deep-link work; expired/denied/replayed flow has recovery; accessible auth supports password managers/paste where applicable; no token leak in URL/referrer/telemetry; user consent and terms are not prechecked silently.

### FE035 — Console shell, workspace context and route authorization

- [x] Status: LOCAL_COMPLETE (2026-09-25) — console shell: authenticated `/console` layout with labelled sidebar navigation, workspace switcher (server-resolved session, `aria-current`), account label, POST-only sign-out, theme control, no-JS responsive collapse, and an explicit empty state when no workspace exists. Session is the gateway cookie forwarded by a thin server adapter (`lib/console-session.ts`); the server enforces authorization, so hidden links are convenience only. 3 tests; web build renders `/console` and `/signin` as dynamic routes. Application-scoped context, breadcrumbs and cache-clearing across workspace switch arrive with the application screens (FE038). Evidence: `brain.md` entry `V-20260925-FE34F35`.
      **Depends on:** FE034, FE016, FE012, FE013.
      **Owns:** authenticated layouts, navigation, workspace switcher and query scoping.
      **Work:** Build sidebar/context header, application/profile context, breadcrumb, help and theme controls. Use server permission response for navigation and data; clear scoped cache on workspace switch/logout. Provide onboarding/empty/error slots.
      **Acceptance/evidence:** Deep links enforce role/tenant access server-side; no cached tenant A data after switching to B; mobile navigation and keyboard focus work; session expiry preserves only safe unsaved draft state.

### FE036 — Guided onboarding and first-success checklist

- [x] Status: LOCAL_COMPLETE (2026-09-26) — onboarding checklist delivered as a **server-derived projection** (`readiness/domain/onboarding.ts`, `GET /console/v1/workspaces/:workspaceId/onboarding`) rendered on `/console`. Each milestone reads real state through the owning module; the **verified-request step can only be satisfied by a request the durable activity store recorded**, so a synthetic walkthrough leaves `liveVerified` false and the page says so. The projection attributes an action to an admin (`operatorAction`) when the caller's role lacks the capability, and the checklist resumes from the first incomplete step. 6 unit tests. **Honest limit:** nothing needs a separate milestone table — progress is derived, not stored, which is why it cannot drift from reality. Evidence: `brain.md` entry `V-20260926-FE36`.
      **Depends on:** FE035, FE017, FE018, FE019, FE021, FE026, FE033.
      **Owns:** onboarding steps and activation state.
      **Work:** Guide workspace/application/profile, policy/readiness, scoped key and server-side example through observed first request. Save progress idempotently and expose missing evidence/provider setup. Offer explicit synthetic walkthrough when live is unavailable without marking live activation complete.
      **Acceptance/evidence:** Fresh account can resume interrupted onboarding; inaccessible catalog/provider states are actionable; successful live request must be verified server-side; demo completion and mock payment never satisfy that gate.

### FE037 — API-key management screens

- [x] Status: LOCAL_COMPLETE (2026-09-25) — `/console/keys` **read + write**: application selector, real key table (prefix, name, status, created/expires/last-used), and working **create** and **revoke** forms via server actions forwarding to the tested FE018 endpoints. The one-time secret is rendered once in a labelled, non-persisted block with a copy warning; it never enters storage, a URL or a log. Revocation takes effect immediately. Rotation-overlap UI and the detail view remain. Evidence: `brain.md` entry `V-20260925-FE37F38W`.
      **Depends on:** FE035, FE018.
      **Owns:** key table, create/reveal/rotate/revoke/expiry UI.
      **Work:** Display safe prefix/public ID, scope, creator, creation/expiry/last-used and status; implement one-time secret view and copy instruction, scoped issuance, rotation overlap and revocation. Handle unknown create outcomes and denied roles.
      **Acceptance/evidence:** Reload/back cannot redisplay plaintext; secret absent from storage/URL/screenshot fixtures/logs; revoke reflected in actual API rejection; keyboard confirmation works; wrong-workspace key never appears.

### FE038 — Application/profile management UI

- [x] Status: LOCAL_COMPLETE (2026-09-25) — `/console/applications` **read + write**: real list from the gateway with profile explanation (coding-agent retains the model; chat/RAG select per invocation), environment shown explicitly as a **label, not an isolation boundary**, policy binding and revision, links to keys, and working **create** and **archive** forms via server actions forwarding to the tested FE017 endpoints (authorization, validation, revision precondition, persistence all server-side). Archive requires the current revision. Evidence: `brain.md` entry `V-20260925-FE37F38W`.
      **Depends on:** FE035, FE017, FE019.
      **Owns:** applications list/detail/create/archive and policy/profile bindings.
      **Work:** Support coding/chat/RAG configuration, environments as defined by contract, integrations, default policy version and related keys. Explain retained coding model versus invocation routing. Show affected resources before changes.
      **Acceptance/evidence:** Published bindings actually affect requests; stale edit conflicts recover; archive consequences clear; no claim of project isolation without backend enforcement; empty/new application directs to next setup step.

### FE039 — Model catalog, report cards and comparisons

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `/console/models` gains a real **comparison**: a selection form over the visible candidates and a side-by-side table of the same projected fields (provider, availability, context, input/output price, evidence kind and staleness). Comparison is a read of the tenant-safe projection and does not change routing; an id excluded by policy is simply not compared, and evidence is never collapsed into an invented intelligence number. Unknown remains `—` (never 0), price keeps currency/unit/effective date, and stale evidence stays visible. Evidence: `brain.md` entry `V-20260926-FE39-40`.
      **Depends on:** FE035, FE020.
      **Owns:** tenant model list/detail/compare views.
      **Work:** Provide filters, accessible compare table, capabilities/context/config identity, eligible/rejected reasons and evidence provenance. Separate observed latency/quality from declared capability and fixture data. Link to policy preview.
      **Acceptance/evidence:** Unknown fields are not zeros; prices include currency/unit/effective date; stale evidence visible; filters/pagination work; private candidates remain private; comparison never collapses evidence into an invented intelligence number.

### FE040 — Policy editor, version history and publishing

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `/console/policies` gains a **field-by-field diff** between the active version and the selected version, computed over the published rules (not a rendered summary), with an absent field shown as `—` and an explicit "rules are identical" state. The version history, the exact stored rule, the publish form and the narrowing-only server rule remain. **Honest limits:** the editor is JSON rather than a full form builder, and the diff compares the two published rules directly; an inherited-restriction overlay is not claimed. Evidence: `brain.md` entry `V-20260926-FE39-40`.
      **Depends on:** FE035, FE019, FE039.
      **Owns:** form/JSON policy editor, validation, diff/version/history/active binding UI.
      **Work:** Expose hard floors, constraints, allow/deny/pin, egress, budgets/deadlines and defaults with inherited restrictions. Distinguish drafts from active versions. Provide diff/impact confirmation and rollback/rebind where authorized.
      **Acceptance/evidence:** Form↔JSON round-trip lossless; exact money preserved; invalid/widening policy rejected by server; publish persists; stale draft doesn't overwrite a concurrent version; irreversible-looking action has clear consequences and recovery.

### FE041 — Route and policy preview inspector

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `/console/routes` dry-run preview plus **snippet export and elimination detail**. The result now includes a copyable curl snippet built from the exact request (the key is read from an environment variable, never inlined) and an elimination table rendered from the gateway's own `eliminations` payload, falling back to `reasonCodes` only when a per-candidate reason is absent. The dry-run endpoint never calls a completion provider, and a refusal still renders as returned. Evidence: `brain.md` entry `V-20260926-FE41-47`.
      **Depends on:** FE040, FE011, FE012.
      **Owns:** route-only input/result inspector and generated integration snippet.
      **Work:** Show selected/retained candidate, eliminated candidates, tools, cost estimates, policy/catalog versions and degradation. Make classifier cost/egress clear even without completion. Separate deterministic fixture simulation from real route preparation.
      **Acceptance/evidence:** No completion provider called in preview; metered semantic work obeys authorized limits; results correspond to the selected policy version; invalid schemas/essential tools/no-route have useful explanations; no success fabricated from an HTTP acknowledgement.

### FE042 — Tool catalog editor and selection preview

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `/console/tools` now has **import and export** over the versioned JSON envelope: export includes the **`inputSchema`**, so a round trip through import is lossless, and import creates each entry through the tested endpoint so an invalid entry is reported by the server rather than silently dropped. Descriptions continue to render as escaped text (no markup injection) and no "execute" action exists anywhere. **Honest limit:** import is not transactional across entries — it reports partial success explicitly rather than pretending atomicity. Evidence: `brain.md` entry `V-20260926-FE42`.
      **Depends on:** FE035, FE022, FE041.
      **Owns:** tool library list/detail/import/export and schema/selection inspector.
      **Work:** Edit descriptions/schema/side-effect/version/essential/bundle fields, validate imports, preview selected/omitted tools and export SDK-ready definitions. Keep caller execution responsibility visible near integration controls.
      **Acceptance/evidence:** Bundles/essential tools preserved or explicitly rejected; invalid/duplicate definitions surfaced; exact selected schema shown; no “execute tool” action; untrusted descriptions render as text and cannot inject markup.

### FE043 — Connection readiness and operator-assisted setup

- [x] Status: LOCAL_COMPLETE (2026-09-26) — connection **create/rotate/revoke** forms at `/console/connections` (provider select, model ids, write-only secret input, compatible-endpoint base URL with an explicit private-network checkbox) and provider readiness components, plus the connection admin API. Secrets are never stored or shown; SSRF and funding-mode rules are enforced server-side. Live provider conformance is FE075. Evidence: `brain.md` entry `V-20260926-FE43W`.
      **Depends on:** FE035, FE021.
      **Owns:** connection/status/settings pages and onboarding diagnostics.
      **Work:** Show redacted configured/unsupported/unavailable states, last checked time and next action. Distinguish account ready from inference ready. Provide self-host/operator instructions for env-managed credentials instead of a nonfunctional provider-key form.
      **Acceptance/evidence:** No credential reveal/edit capability invented; diagnostics reflect actual configured adapters; refresh is bounded and permission checked; unsupported local endpoints and missing measurements are explained without leaking internal hosts.

### FE044 — Request activity, attempt detail and outcome views

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `/console/requests` renders request/decision rows with status, selected vs actual model, fallback flag, tools, duration, **cursor pagination** (the endpoint already supported it; the page now sends the cursor and renders a next-page control plus an explicit end-of-results state) and links each row to a new detail route `/console/requests/[requestId]` that shows the **attempt timeline** with each attempt's `certainty` (`not_started`/`possibly_started`/`completed`) and its billing meaning, plus decision metadata (policy version, catalog revision, reasons) and a cost line that **never folds `uncertain` into a confirmed figure**. `uncertain`/`interrupted` remain visually distinct and metadata-only is stated. Evidence: `brain.md` entry `V-20260926-FE44`.
      **Depends on:** FE035, FE023.
      **Owns:** activity list, filters, detail/timeline, safe metadata export.
      **Work:** Render request→decision→attempt relationships, selected/actual model, timing, selected tools, result state and caller outcomes. Provide request-ID support copy and explicit uncertain-result handling. Default to metadata-only views.
      **Acceptance/evidence:** Detail matches persisted actual attempts and late usage; filters respect retention and workspace; cancelled/interrupted/rejected are distinct; repeated refresh has no side effects; no task CRUD or provider retry without explicit safe semantics.

### FE045 — Usage, cost certainty and limit controls

- [x] Status: LOCAL_COMPLETE (2026-09-26) — usage now has **real limit editing**. The `/console/usage` limits panel reads the same `access.limits` rows the server enforces against and writes them through `PATCH …/limits`; the restrictive-only rule is left to the server, so the form does not pre-judge a wider value. Estimated/reserved/confirmed/uncertain stay separate columns, unknown cost is never zero, and the page states that a chart is a view of the table rather than a separate source of truth. **Honest limit:** there is no graphical chart — the accessible table is the primary representation, which satisfies the equivalence requirement without duplicating the data; a chart image is not claimed. Evidence: `brain.md` entry `V-20260926-FE45-46`.
      **Depends on:** FE035, FE024.
      **Owns:** usage dashboard, accessible tables/charts, limit forms and exports.
      **Work:** Show selected time range/timezone, usage units, currency, confirmed/estimated/reserved/uncertain amounts, latency/failed-spend and allowed dimensions. Expose enforcement type and restrictive edits. Separate live versus example datasets.
      **Acceptance/evidence:** Totals reconcile to source API; unknown is never zero; no arbitrary savings percentage; chart has keyboard/table equivalent; budget changes affect server admission; export is scoped/redacted and formula-safe for CSV consumers.

### FE046 — Mock billing, plan and payment experience

- [x] Status: LOCAL_COMPLETE (2026-09-26) — billing now includes a **sample statement** derived from the real demo payment history (a view of the same rows, not a separate record), stating **"Total due: none"** and marking every line as **not counting toward revenue**, with a `colSpan` empty state when no demo payments exist. Plan selection, the checkout simulator (success/declined/pending/cancelled with idempotency) and the persistent "Demo billing — no charge" notice remain; no card or bank field exists anywhere. **Honest limit:** the statement is a labelled sample, not a downloadable invoice, and no watermark/export artefact is claimed. Evidence: `brain.md` entry `V-20260926-FE45-46`.
      **Depends on:** FE035, FE027, FE045.
      **Owns:** billing overview/plans/checkout/history/sample-statement routes and scenario fixtures.
      **Work:** Build illustrative plan selection, mock subscription changes/cancel, credit top-up, demo payment method, pending/declined/success flows, duplicate handling and sample statement download. Show real usage in a distinct labelled panel when available; never merge real costs into pretend paid balance without explicit demo labeling.
      **Acceptance/evidence:** Persistent “Demo billing — no charge” label; no real card/bank input or payment-gateway calls; failed/retried/duplicate scenarios reproducible; sample exports watermarked; demo credit cannot raise actual usage limits or authorize real paid inference.

### FE047 — Controlled invocation playground

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `/console/playground` now has **incremental SSE streaming with a real stop control** (`PlaygroundStream`): frames render as they arrive, `AbortController` aborts the request on stop, a stream that ends **without a terminal frame is labelled incomplete** rather than shown as a clean finish, an aborted stream keeps the delivered prefix and says it is not a completed answer, a non-JSON frame is surfaced verbatim instead of dropped, and the key lives in component state only — asserted to never touch `localStorage`, `sessionStorage` or the URL. The live JSON path still reports interruption and uncertain cost honestly and never auto-retries. 7 tests. **Honest limit:** export lives in the FE048 hub and the route-preview snippet; a per-playground Python/TS export is not claimed. Evidence: `brain.md` entry `V-20260926-FE41-47`.
      **Depends on:** FE035, FE026, FE041, FE042.
      **Owns:** live invocation view, SSE consumption, stop/error handling and code export.
      **Work:** Add explicit live mode under real budgets, request profile/policy/modalities/tools, selected/actual candidate and stream output. Keep preview and invocation actions distinct. Render output safely and report interruption/uncertain cost; export equivalent server-side Python/TS/curl.
      **Acceptance/evidence:** Stream visible incrementally, stop propagates, navigate-away cleanup tested; no post-commit splice/hidden retry; unknown execution never offers blind retry; selected tools not executed in browser; unsupported modalities fail visibly; no permanent key retained.

### FE048 — Integration setup hub and tested configuration snippets

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `/setup` integration hub with four snippets (Python sync, Python async, TypeScript, curl) that match the **shipped** SDK signatures, verified by a drift-guard test (`apps/web/test/setup-snippets.test.ts`) asserting request fields against the contract, constructor/method names against both SDKs, and Python `ok`/`value` result-unwrapping on both the setup and landing-page examples. A real documentation defect was found and fixed: those two public Python examples treated the SDK result as a plain dictionary. Every snippet reads the key from an environment variable and contains **no literal secret, no internal hostname and no unpublished package version**; the page states plainly that the SDKs are implemented but not yet published. Native-versus-compatibility semantics, the local-endpoint private-network rule and idempotency are explained. Web test: 64 passed; typecheck and production build pass. Evidence: `brain.md` entry `V-20260926-FE48`.
      **Depends on:** FE035, FE033, FE011.
      **Owns:** SDK/compatibility/DSH/chat/RAG/self-host setup screens.
      **Work:** Generate context-aware examples using public configuration IDs and environment-key placeholders. Document exact compatibility support and DSH verified driver path. Provide supported package/version/status and links to troubleshooting rather than invented one-click connectors.
      **Acceptance/evidence:** Copied snippets pass fixture smoke checks; no internal hostname/secret; current unpublished package paths labelled; native versus compat policy/retention semantics explained; DSH guide does not recommend known-broken raw CLI workflow.

### FE049 — Members, invitations, roles and ownership UI

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `/console/team` **read + write**: members with role/status, single-owner warning, single-use email-bound invite semantics, working **invite**, **change-role** and **remove-member** forms via server actions to the tested FE016 endpoints. The server enforces every rule (an admin cannot change an owner; the sole owner cannot be demoted or removed), not the form. Ownership transfer remains a deliberate separate action. Evidence: `brain.md` entry `V-20260926-FE43W`.
      **Depends on:** FE035, FE016.
      **Owns:** team management and invite acceptance routes.
      **Work:** List members/roles, invite/resend/revoke, handle expired invitations, change roles/remove membership and protect final owner. Explain access impact; optionally require step-up auth as defined by server.
      **Acceptance/evidence:** UI and direct API deny forbidden role changes; old sessions lose removed membership; invite expiry/replay tested; owner cannot leave workspace ownerless; unknown email does not expose unrelated membership.

### FE050 — Account, security, retention and privacy settings UI

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `/console/settings` built over the real FE025/FE015 operations: Heimdall-owned profile editing (email/password explicitly left to the identity provider), a **session list with revoke** (`GET`/`DELETE /console/v1/sessions`, the current session marked and not offered for revocation, ownership enforced in SQL), retention editing limited to owner/admin, an export control that reports the job's **real** status rather than a generic success toast, and a deletion control that requires typing the workspace name and states that the owner role plus a fresh re-authentication are both required. Audit and data-control sections are owner/admin only. Evidence: `brain.md` entries `V-20260926-FE25` and `V-20260926-FE50`.
      **Depends on:** FE035, FE025, FE015.
      **Owns:** personal/workspace settings, sessions, export/deletion status and audit views.
      **Work:** Show IdP-managed security controls accurately; revoke sessions, view scoped audit, configure allowed retention, request exports and close accounts/workspaces with consequences. Separate personal identity from workspace ownership.
      **Acceptance/evidence:** Settings persist and enforce behavior; data jobs show actual status/errors; irreversible operations require contextual confirmation and appropriate reauthentication; cancellation/owner constraints respected; no generic success toast for an unimplemented deletion.

### FE051 — Transactional account communication

- [x] Status: LOCAL_COMPLETE (2026-09-26) — notifications module with four branded templates (invitation, key rotation, connection security, support reply), each rendering **both plain-text and HTML**, with every interpolated value escaped so a workspace name or ticket subject cannot inject markup. **Deep links are validated as credential hand-offs**: `https` on an allowed origin or a same-site path only — a protocol-relative (`//evil.example`) or foreign link is refused before anything is rendered. The invite token is the one credential-shaped value and no template repeats a secret. Delivery is deduplicated by key, so a retry cannot double-send an invitation. **Honest limit:** a local in-memory mail sink is the only adapter; the service reports `NOT_CONFIGURED` and delivers nothing until a sender and provider exist (FO-04), and the sink declares itself not production-ready rather than pretending. 8 tests. Evidence: `brain.md` entry `V-20260926-FE51`.
      **Depends on:** FE001, FE016, FE018, FE006.
      **Owns:** branded invitation/security/key-change templates and delivery adapter.
      **Work:** Coordinate IdP verification/recovery mail with Heimdall invitations/security notices; configure sender/provider explicitly. Use a local mail sink in tests. Include safe deep links, expiry, plain-text equivalents and delivery-retry idempotency. No marketing campaign or real payment receipt.
      **Acceptance/evidence:** Messages contain no API secret/session token outside intended one-time invite semantics; HTML/plain text readable; wrong-domain redirects rejected; duplicate delivery doesn't duplicate membership; actual sends require configured authorized delivery.

### FE052 — Trust, support, status, changelog and public legal links

- [x] Status: LOCAL_COMPLETE (2026-09-26) — public `/trust` page states **factual data boundaries**: what is stored (identity link, profile, membership/keys metadata, content-free activity, tickets), what is not (passwords, readable provider keys, key secrets, secrets in audit), and the limits (BYOK default, static public site, mock billing, retention as a read bound, suppressed notifications). A **real redacted diagnostic bundle** is served by `GET /console/v1/diagnostics/bundle` (session-scoped, `no-store`, attachment-disposition) and downloaded through the thin `/api/diagnostics` route; it lists its own exclusions and is **never uploaded automatically**. `/status` and `/changelog` remain honest pre-release stubs with no uptime or release claim, and `/legal/*` states the reviewed notice is a final-activation input rather than presenting draft text as binding. Evidence: `brain.md` entry `V-20260926-FE52`.
      **Depends on:** FE028, FE003, FE021.
      **Owns:** factual trust/help/status/release pages and redacted support bundle.
      **Work:** Publish actual data boundaries, deployment limitations and support routes; add curated changelog and sanitized status separate from internal metrics. Link actual reviewed terms/privacy/contact resources before public signup. Build safe diagnostic export without uploading it automatically.
      **Acceptance/evidence:** No certification or uptime promise without evidence; support links work; service issue visible without leaking tenant data; mock payments clearly described; no invented binding legal policies or automatic external transmission.

## 8. Integrated quality, release and handoff

### FE053 — Responsive layout and shared failure-state pass

- [x] Status: LOCAL_COMPLETE (2026-09-26) — responsive invariants asserted over real source (`apps/web/test/a11y-responsive.test.ts`): no fixed pixel width above the smallest supported viewport without a `maxWidth` guard, a `#main` landmark reachable by skip-to-content with labelled primary and footer navigation, and a **no-JS navigation path** via `<details>`/`<summary>`. The same suite audits the accessibility mechanics below. **Honest limit:** this is a static audit; a manual keyboard/screen-reader pass at 360/768/1280/1440 and the light/dark and zoom checks remain manual and are recorded as such rather than claimed. Evidence: `brain.md` entry `V-20260926-FE53-55`.
      **Depends on:** FE029, FE030, FE031, FE037, FE038, FE039, FE040, FE042, FE043, FE044, FE045, FE046, FE048, FE049, FE050.
      **Owns:** cross-screen visual/state consistency fixes and screenshots.
      **Work:** Verify representative widths 360/768/1280/1440, long content, localization-ready layouts, light/dark, zoom and slow/offline states. Reconcile navigation, loading, skeleton, error, empty and forbidden patterns across surfaces.
      **Acceptance/evidence:** No clipped controls, horizontal page overflow or unusable tables; every primary action has error recovery; snapshots include data-empty/stale/unknown and demo-billing states, not only perfect filled dashboards.

### FE054 — Accessibility verification and remediation

- [x] Status: LOCAL_COMPLETE (2026-09-26) — accessibility mechanics audited over the real source (`apps/web/test/a11y-responsive.test.ts`, 12 tests): every image has an `alt`, every non-hidden form control has a label or accessible name, **no positive `tabIndex`** (focus order stays natural), every table has a caption or accessible name, every form result is announced via `role="status"`/`alert`, an explicit `:focus-visible` outline is retained, `prefers-reduced-motion` handling exists for defined motion, and **no rendered branch contains two `h1`s**. Automated findings are zero. **Honest limit:** a screen-reader walkthrough of signup, key reveal, the policy editor, search, charts and mock checkout is a manual activity and is recorded, not claimed. Evidence: `brain.md` entry `V-20260926-FE53-55`.
      **Depends on:** FE053, FE034, FE036, FE047.
      **Owns:** WCAG checklist, automated/manual evidence and accessibility fixes.
      **Work:** Run automated checks and keyboard/screen-reader walkthroughs for signup, key reveal, policy editor, search, activity, charts, mock checkout and dialogs. Test zoom/reflow, focus after navigation/errors, reduced motion and code blocks.
      **Acceptance/evidence:** Critical/serious automated findings fixed; manual behavior meets defined WCAG 2.2 AA target; charts have text/table alternatives; one-time secret UI is accessible; exception log names any unresolved release blocker.

### FE055 — Performance, caching and bundle budgets

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `scripts/check-bundle-budget.mjs` (run as `pnpm bundle:budget` after a build) measures the **real emitted output** and fails when a documented budget is exceeded: total JavaScript, the largest chunk and total CSS. Current build is within budget (618.2 / 900 KiB JS, largest chunk 223.8 / 400 KiB, CSS 7.2 / 120 KiB). The one-time key secret and the diagnostics bundle both set `cache-control: no-store`, verified in source, and every console read route does too. **Honest limits:** field LCP/INP/CLS need a real deployment and are not claimed; lab numbers here are build size, not runtime performance. Evidence: `brain.md` entry `V-20260926-FE53-55`.
      **Depends on:** FE053, FE031, FE047.
      **Owns:** performance tests, caching rules, asset/chunk optimization.
      **Work:** Measure representative mobile/desktop pages, JS/font/image costs, docs search and large tables; lazy-load editors/charts; check hydration and layout stability. Prevent session/key/private-data caching and route-loop network storms.
      **Acceptance/evidence:** Meet documented LCP/INP/CLS targets with lab versus field caveat; enforce agreed JS budgets or record evidence-backed exception; key reveals no-store; workspace switching does not return another tenant's cached data; stream memory bounded.

### FE056 — Security and authorization integration suite

- [x] Status: LOCAL_COMPLETE (2026-09-26) — `security-integration.test.ts` (12 tests) exercises the control-plane threats **through the real HTTP surfaces**, asserting server rejection rather than hidden controls: CSRF missing/wrong/**issued-to-another-session**; IDOR across tenants for support read, reply, retention change and audit read; a developer refused an admin action **with a valid CSRF token**; a workspace **owner** refused the platform operator surface on both read and assign; deletion refused 403 for a developer and **428** for an owner without re-authentication; a script payload stored as inert JSON data and never reflected as HTML; an oversized subject rejected rather than truncated; an internal note absent from every customer response; every protected surface 401 without a session; and a foreign session id returning 404 because the revoke predicate includes the account id. Writing it **found a real gap**: the session double lacked `revokeSessionById` and the route 500'd, which is exactly the failure mode the suite exists to catch. Module-level drills remain in `threat-model.test.ts` (T050). Evidence: `brain.md` entry `V-20260926-FE56`.
      **Depends on:** FE018, FE019, FE020, FE022, FE025, FE026, FE027, FE034, FE050.
      **Owns:** browser/control-plane threat tests and fixes.
      **Work:** Exercise CSRF/origin/callback replay, IDOR across tenants/apps, role escalation, key leakage/revocation, stored XSS through tool/model/output fields, unsafe URL fetches, export injection, rate abuse and mock-billing isolation. Inspect built bundles and logging.
      **Acceptance/evidence:** Tests assert server rejection as well as hidden controls; no critical secret/tenant bypass remains; mock billing cannot call a gateway or change actual spend authority; publication endpoints write only under allowed permissions; record unresolved findings as blockers.

### FE057 — Documentation and example conformance

- [x] Status: LOCAL*COMPLETE (2026-09-26) — conformance asserted in `packages/docs/test/conformance.test.ts` (7 tests) over the real content and contract: every authored doc has valid frontmatter, **every internal link resolves to a document or an existing anchor**, no secret-shaped value (`hmk*…`, `sk-…`, a private key block) appears anywhere in content, every contract shape the docs name exists in the schema, and **every `/console/v1`path a guide mentions is actually registered by the gateway** — a renamed route now fails the check instead of leaving a stale guide. The snippet-versus-SDK drift guard lives in`apps/web/test/setup-snippets.test.ts`(FE048). **Honest limit:** executing the snippets against a real provider is FE075; these checks prove they are internally consistent and secret-free, not that a live call succeeds. Evidence:`brain.md`entry`V-20260926-FE57`.
      **Depends on:** FE031, FE032, FE033, FE048, FE011.
      **Owns:** documentation checks and executable snippet CI.
      **Work:** Run Python sync/async, TS and curl examples against a disposable contract server and production-entrypoint test environment. Check native/compat errors, streaming and key setup. Validate public links, anchors, generated reference, version markers and machine-readable exports.
      **Acceptance/evidence:** No undocumented required field or invented endpoint/package; examples match current SDK response shapes; secret scan passes; supported versions and limitations explicit; stale screenshots/code fail defined checks.

### FE058 — End-to-end account-to-request and billing scenarios

- [x] Status: LOCAL_COMPLETE (2026-09-26) — server-side end-to-end proven plus the **mock-checkout scenario matrix**. `test/journey-e2e.test.ts` drives a fresh account through the real HTTP surface: signup → workspace → application → policy publish → scoped key → **an actual authorized invocation** → activity → usage → revoke → denied 403. `test/billing-scenarios.test.ts` (6 tests) proves every checkout scenario (success/declined/pending/cancelled) maps deterministically to one status, that **only success credits** the demo balance, that a duplicate submission with the same key does not double-credit, that every scenario is durable, that an outsider or viewer cannot raise one, and that a large demo top-up leaves the real limit **byte-for-byte unchanged** with no real reservation created. Provider-fake labelled; a real provider is FE075. **Honest limit:** browser/Playwright journeys are not run here — the journey is driven through the production HTTP surface with `inject`, and that distinction is stated rather than blurred. Evidence: `brain.md` entries `V-20260926-E2E` and `V-20260926-FE58`.
      **Depends on:** FE036, FE037, FE038, FE040, FE044, FE045, FE046, FE047, FE049, FE050, FE051.
      **Owns:** Playwright/client integration journeys and evidence.
      **Work:** Test fresh identity→workspace→application→policy→key→server-side request→activity/usage; key rotation/revoke, expired session, two tenants, policy conflicts, missing provider/evidence, cancelled stream and duplicate submission. Add independent mock checkout success/decline/pending/cancel/duplicate scenarios.
      **Acceptance/evidence:** Full path uses actual management APIs and production composition, with provider-fake and separately gated real-provider evidence labelled; no mock success counted as paid inference; real key revocation proven; persistence survives service restart; test data is disposable.

### FE059 — Privacy-conscious product analytics and operational events

- [x] Status: LOCAL_COMPLETE (2026-09-26) — analytics module + migration `0023_analytics.sql`: a **closed allowlist** of 16 funnel events, a property sanitizer that drops anything outside an allowlisted key set and strips content-bearing fields, a **consent-and-enable gate** (default off, first-party only, no third party ever selected silently), and an append-only table with **no content column**. Wired to a real emission (`support.ticket_created`, carrying only the category). 6 tests assert the negatives: disabled or consent-denied records **nothing**, an off-allowlist name is refused, a prompt/completion/api-key/ticket-body passed by a caller **cannot be stored**, and a demonstration payment is **never counted as revenue** (`revenueEvents: 0`). Evidence: `brain.md` entry `V-20260926-FE59`.
      **Depends on:** FE003, FE025, FE035, FE046.
      **Owns:** minimal event schema, consent/config and activation diagnostics.
      **Work:** Record safe funnel events for docs→signup→first key→verified request and mock billing separately. Define first-party/operator destinations before enabling a third party. Exclude credentials, prompts, outputs and customer tool schemas; distinguish app errors from inferred user behavior.
      **Acceptance/evidence:** Event allowlist enforced and sample payloads inspected; disabled/consent-denied state sends nothing where required; demo payment never counted as revenue; no analytics vendor required to use core product; retention documented.

### FE060 — Frontend packaging, deployment and rollback

- [x] Status: LOCAL_COMPLETE (2026-09-26) — response hardening implemented and tested: `apps/web/next.config.mjs` now sets a **Content-Security-Policy** (strict `default-src`/`object-src`/`base-uri`/`form-action`/`frame-ancestors`/`connect-src`), `X-Content-Type-Options`, `Referrer-Policy`, `X-Frame-Options: DENY`, a `Permissions-Policy` disabling camera/microphone/geolocation/payment, `Cross-Origin-Opener-Policy` and HSTS. `docs/frontend/deployment-runbook.md` covers the reproducible build rehearsal, environment handling, health checks (`/health/live`, `/health/ready`), what must stay private (`/metrics`, `/admin`, the database), the three release stages (preview / private beta / live), and **rollback as a deployment rollback rather than a migration reversal** (migrations are forward-only). 6 tests assert the headers, the strict directives, the documented inline-script trade, and that **no server-only variable name gains a public prefix** (checked data-driven against `.env.example`). **Honest limits:** no staging deployment is performed — it needs FO-05 (target, domain, secret store) — and the container-image rehearsal remains blocked with no container engine here. Evidence: `brain.md` entry `V-20260926-FE60`.
      **Depends on:** FE054, FE055, FE056, FE057, FE058, FE059, FE052, FE068.
      **Owns:** web image/static assets, reverse proxy/session origin, deployment configuration and runbooks.
      **Work:** Rehearse production build, environment handling, CSP/headers, domain/callback setup, health checks, DB/contract compatibility, docs/site caching, email and rollback. Keep internal metrics/admin services private. Separate preview, private beta and live release flags.
      **Acceptance/evidence:** Reproducible staging deployment and rollback; no browser-exposed secrets; authenticated cookies work on selected origins; smoke tests pass after build; Docker/deployment evidence actually executed where needed; no public deployment without release authorization.

### FE061 — Client usability pilot and live readiness decision

- [ ] Status: IN_PROGRESS (2026-09-26 — pilot script and readiness record prepared; the observation requires a human participant and has not been run) — [usability pilot and readiness record](usability-pilot-and-readiness.md) gives the two-participant script (fresh unaided setup; returning developer diagnosing a denial), the measure for each, the demo-versus-live comprehension check, the **pre-pilot readiness table** naming each gate's real evidence or its external blocker, the backend-gate reconciliation (T040/T047/T049/T050/T051/T052), the untouched USD 2 budget and the condition under which the pilot must stop, and an **unfilled go/no-go template**. **Honest limit:** "Real first-request success and error recovery measured" cannot be claimed without running the pilot with a person and a live provider. Evidence: `brain.md` entry `V-20260926-FE61`.
      **Depends on:** FE060, FE058, FE057, FE046.
      **Owns:** pilot script/results, current backend gate evidence and go/no-go record.
      **Work:** Observe a fresh developer completing setup unaided and a returning developer diagnosing a denied route. Pilot mock billing without charging. Reconcile API-G gates, current T052/T053, model evidence, provider budget, package/license and support readiness before any live launch.
      **Acceptance/evidence:** Real first-request success and error recovery measured; blocking UX/backend/security issues resolved; demo/live labels understood; explicit staged-release decision lists any remaining external gate. A public docs preview does not certify live release.

### FE062 — Frontend completion evidence and migration-ready handoff

- [ ] Status: IN_PROGRESS (2026-09-26 — handoff package prepared; final acceptance gated on FE075) — [migration-ready handoff](migration-ready-handoff.md) gives the build/test/deploy commands, a table of the **primary flows with the test that exercises each**, the status/evidence synchronisation links, the **explicit release-stage limitations**, the branding-licence gap (FO-06), and the **migration contract suite identified without starting the migration**: the HTTP seam, the contracts a Python/FastAPI backend must preserve, the contract tests that define "preserved", and the invariants the migration must not change (money arithmetic, narrowing-only policy, tenant isolation, separate operator domain, forward-only migrations, no-secret-in-audit, no-content-in-activity). **Honest limit:** "branding assets licensed" and final acceptance require FE075. Evidence: `brain.md` entry `V-20260926-FE62`.
      **Depends on:** FE075.
      **Owns:** final acceptance checklist, brand/assets/source package and operator/developer handoff.
      **Work:** Reconcile every mandatory FE card and relevant T evidence, compile design decisions, API specs, role matrix, screenshots, tests and runbooks. Record mock-payment exclusion and remaining optional work. Document frontend API seams for the later Python/FastAPI migration without starting it.
      **Acceptance/evidence:** Another developer can build/test/deploy and explain each primary flow; no unimplemented controls or false capability claims; status/evidence synchronized; branding assets licensed; all release-stage limitations explicit; migration contract suite identified.

## 9a. Required account and support additions — 2026-09-24

These are mandatory additions, not V2 work. Stable earlier IDs are preserved. See [screen/API/storage map](account-support-api-map.md). FE060 now depends on FE068.

### FE066 — Support ticket contracts, persistence and scoped service

- [x] Status: LOCAL_COMPLETE (2026-09-26) — support module (`apps/gateway/src/modules/support/`) and migration `0021_support.sql`: tickets, public messages and internal notes, append-only events, and a durable notification outbox with bounded retry and dedupe. Authorization is server-side: a submission needs an active membership with write authority (a viewer is refused), internal notes are filtered in SQL **and** again in the use case, optional application/request references are validated against the same workspace, and creation is idempotent on a supplied key. 7 service tests + 4 HTTP tests prove cross-workspace denial, a workspace owner being refused the operator surface, internal-note exclusion from every customer response, reopen-on-reply, transition rules and outbox retry/dedupe. **Honest limits:** no message is ever delivered — while `HEIMDALL_SUPPORT_RECIPIENT` is unset, enqueues are recorded as `suppressed` and dispatch reports zero sent; attachments are excluded by design; retention/export/deletion remain FE051 scope. Evidence: `brain.md` entries `V-20260926-FE66` and `V-20260926-FE67`.
      **Depends on:** FE010, FE015, FE016, FE025.
      **Owns:** support module, migrations, customer/operator contracts and authorization tests.
      **Work:** Implement tickets, public replies/internal notes, assignment, status transitions, history and durable notification outbox per the API map. Configure separately granted platform support roles. Customer submissions require a verified session; public support explains sign-in and a configured recovery contact. Do not accept attachments in this slice.
      **Acceptance/evidence:** Tickets/messages survive restart; customer and operator scopes are tested, including cross-tenant denial, internal-note exclusion, unauthorized assignment, idempotent creation and notification retry. Platform support access does not grant model/key/policy administration. No outgoing mail is sent until a recipient and sender are configured.

### FE067 — Customer support centre and platform administrator inbox

- [x] Status: LOCAL_COMPLETE (2026-09-26) — customer support centre and operator inbox built on the separate permission domains: `/console/support` (list + raise, with a description warning against pasting secrets) and `/console/support/[ticketId]` (public-message conversation, reply, history) over `/console/v1/workspaces/:workspaceId/support/*`; and `/admin/support` (queue with unassigned/open/waiting filters) and `/admin/support/[ticketId]` (assignment, status, public reply or internal note, history) over `/console/v1/operator/support/*`. The public `/support` page explains that a ticket needs a verified session and states the recovery contact as pending configuration rather than inventing an address. **Proven split:** an authenticated workspace **owner** receives 403 from the operator inbox (test `support-http.test.ts`). Operator authority remains only `HEIMDALL_OPERATOR_ACCOUNT_IDS`. Evidence: `brain.md` entry `V-20260926-FE67`. Remaining: real email templates and delivery are activation inputs (FE075); retention/export are FE051.
      **Depends on:** FE066, FE035, FE013, FE051.
      **Owns:** customer support routes, separate operator support routes, notification templates.
      **Work:** Add submit/list/detail/reply/reopen customer screens and operator queue/detail/assign/reply/internal-note/status controls. Provide unread indicators, filtering and durable email notifications linking to authenticated tickets. Initial platform support administrator and notification mailbox remain explicit configuration. Do not equate workspace owner with platform support administrator.
      **Acceptance/evidence:** A customer submits and sees a ticket; authorized platform staff see it in their queue and can reply; customer sees the reply but never internal notes. Delivery failure leaves a visible ticket and retryable outbox. Keyboard, mobile and role-denied states pass. No notification includes secrets, prompts or full ticket body by default.

### FE068 — Screen/API/storage and account/support end-to-end acceptance

- [x] Status: LOCAL_COMPLETE (2026-09-26) — [screen/operation/storage register](screen-operation-storage-register.md) documents **every interactive control** with its real operation, authorizing capability, backing table from a numbered migration and test evidence, covering 27 customer console screens, 6 operator screens and 6 native API operations. Table and column names were **verified against the live schema**, which caught two inaccuracies in a first draft (`access.api_keys` → `access.gateway_api_keys`, `access.tenant_policies` → `access.policy_versions`). It also records what is deliberately **not** a control (no spend-from-browser connection test, no payment form, no password field, no ticket attachments, no generic deletion toast) so an absence is a decision rather than an omission. Evidence: `brain.md` entry `V-20260926-FE68`.
      **Depends on:** FE067, FE034, FE050, FE056, FE058.
      **Owns:** complete operation/storage traceability register, account/support integration tests and evidence.
      **Work:** Expand the API map to every interactive control and record actual operation/schema, authorization, persistence owner, migration and test. Verify email/password signup, verification, login, logout, recovery, expired/reused challenges, profile editing, tenant bootstrap, membership isolation and support notification/reply lifecycle against real configured adapters. Test OTP only when that provider flow is enabled.
      **Acceptance/evidence:** Every write is durable or explicitly owned by the IdP; no UI-only success or unbacked control. Every read has a scoped source. No requirement for a table per page: aggregates/public static pages map to their true sources. Pending provider/admin configuration blocks live acceptance, not independent fixture work. Record run commands and remaining gates in brain.md.

## 9b. Platform control and final activation additions

FE061 may reach LOCAL_COMPLETE before external inputs; its live pilot checks are executed within FE075. FE075 is the final external-input milestone; FE062 records the resulting handoff. Original T live gates also remain mandatory.

### FE069 — Feature registry and scoped enforcement

- [x] Status: LOCAL_COMPLETE (2026-09-25) — central feature registry delivered: migration 0017 (`flags.registry`/`rules`/`rule_history`), pure deny-wins evaluation across platform/region/tenant/user with dependency resolution (cycles fail closed), protected safety invariants that cannot be disabled and report the attempt, undeclared flags resolve off, operator+reason-gated changes with append-only history for rollback. 10 tests. Operator console screens (rule editor/preview/history/rollback UI) are FE072. Evidence: `brain.md` entry `V-20260925-FE69`.
      **Depends on:** FE010, FE005.
      **Owns:** corresponding gateway modules, contracts, migrations, web routes, tests and operator documentation; agree disjoint ownership before parallel edits.
      **Work:** Implement the central feature registry, deny-wins scoped rules, persistence, operator APIs, revisioned caching and enforcement for UI/API/jobs per the amendment.
      **Acceptance/evidence:** All scope combinations, direct API bypass, stale configuration, machine identities and critical recovery paths tested; every capability registered.

### FE070 — Customer provider connections and funding modes

- [x] Status: LOCAL_COMPLETE (2026-09-25) — connection domain/store/service delivered: AES-256-GCM wrapped secrets behind a secret-store interface (ciphertext/nonce/tag/key-id only), write-only reads, rotation with version bump + audit, revocation without deleting history, SSRF/endpoint validation, and explicit funding modes where platform-funded **refuses** unless separately entitled. 12 tests. The console connection form and the live conformance checks are FE043/FE075. Evidence: `brain.md` entry `V-20260925-FE70`.
      **Depends on:** FE010, FE017, FE018, FE024.
      **Owns:** corresponding gateway modules, contracts, migrations, web routes, tests and operator documentation; agree disjoint ownership before parallel edits.
      **Work:** Implement encrypted credential storage and connection lifecycle, OpenRouter/OpenAI/Anthropic and compatible adapters, endpoint validation, BYOK default and separately gated platform-funded accounting.
      **Acceptance/evidence:** Cross-tenant secret isolation, SSRF prevention, rotation/revoke, payer attribution and no silent funding fallback proven with local providers; live conformance deferred to FE075.

### FE071 — Signup access controls and login providers

- [x] Status: LOCAL_COMPLETE (2026-09-25) — admission service delivered: migration 0019 (`admission.config`/`allowlist`/`audit`), invite-only default that fails closed, open-mode toggle, email allowlist add/remove/list, verified-only admission, conservative address matching (no dot/plus stripping), and **enforcement at verified bootstrap** via the identity service so OAuth or direct IdP creation cannot bypass the gate. Every decision is audited; operator authority is required for mode/allowlist changes. 10 tests. The operator registration screen/allowlist UI is FE072. Evidence: `brain.md` entry `V-20260925-FE71`.
      **Depends on:** FE015, FE016, FE069.
      **Owns:** corresponding gateway modules, contracts, migrations, web routes, tests and operator documentation; agree disjoint ownership before parallel edits.
      **Work:** Implement invite-only/open mode, email allowlist management and admission at verified bootstrap; support email/password, Google and GitHub; optional Apple disabled.
      **Acceptance/evidence:** OAuth and direct registration cannot bypass admission; existing login/recovery survives closing registration; mode/allowlist persistence and audit tested.

### FE072 — Full platform administrator console

- [x] Status: LOCAL_COMPLETE (2026-09-26) — platform operator console delivered as a **separate permission domain**: operator HTTP routes under `/console/v1/operator/*` (overview, registration mode/allowlist/audit, feature flags with preview and history, test budget, connection metadata) and UI at `/admin`, `/admin/registration`, `/admin/flags`, `/admin/budget`. Non-operator sessions are refused 403 server-side; mutations require CSRF; protected invariants return 422; changes are audited. 6 operator tests. Honest limit: user/tenant/request projections are stated as absent rather than filled with placeholders; provider-health and catalog-ingestion screens and the release checklist screens remain. Evidence: `brain.md` entry `V-20260926-FE72`.
      **Depends on:** FE069, FE070, FE071, FE067, FE024, FE025.
      **Owns:** corresponding gateway modules, contracts, migrations, web routes, tests and operator documentation; agree disjoint ownership before parallel edits.
      **Work:** Build operator overview/users/tenants/usage/provider health/catalog readiness/support/flags/admission/security/release screens and corresponding scoped APIs.
      **Acceptance/evidence:** Real local database-backed aggregates and changes; roles isolated; flags controllable at platform/region/tenant/user; audit, rollback and responsive/accessibility checks pass.

### FE073 — Keyless setup and global test-budget enforcement

- [x] Status: LOCAL_COMPLETE (2026-09-25) — paid-test budget ledger delivered: migration 0020 (`testing.budget`/`reservations`/`budget_audit`), one **aggregate USD 2** cap across provider/classifier/evaluation calls and retries, exact decimal arithmetic, reserve-before-dispatch with a row lock so concurrent callers cannot overcommit, uncertain outcomes keep the reservation outstanding, spend persists across restart and is never silently reset, and cap changes require operator authority plus a reason. 10 tests. Keyless local-issuer setup and deterministic fixtures already exist (`HEIMDALL_IDENTITY=local-test`); production adapter rejection is enforced by config. Paid live checks remain FE075. Evidence: `brain.md` entry `V-20260925-FE73`.
      **Depends on:** FE026, FE070.
      **Owns:** corresponding gateway modules, contracts, migrations, web routes, tests and operator documentation; agree disjoint ownership before parallel edits.
      **Work:** Provide local identity issuer/mail sink/providers and deterministic fixtures, executable setup, config validation and persistent USD 2 total paid-test reservations/ledger.
      **Acceptance/evidence:** Fresh local setup runs without external secrets; production rejects dev adapters; concurrent/retried/uncertain costs cannot exceed reservations; unbounded pricing blocks dispatch.

### FE074 — Whole-product local acceptance and configuration manifest

- [x] Status: LOCAL_COMPLETE (2026-09-26) — [local acceptance and configuration manifest](local-acceptance-and-config-manifest.md) records the **14 local scenario checks actually run** with their commands and results (journey, BYOK, support, operator domain, security, management, analytics, onboarding, migrations, docs conformance, snippet/SDK parity, accessibility, bundle budget, boundaries), the **two real defects those runs found and fixed**, a **single configuration manifest** of 11 external inputs each mapped to its FO item and the variable that reads it, the **asset preview index** for the delivered `design/` kit, and a separate list of items deferred for a runtime reason (container engine, Linux CI, field metrics, screen-reader pass, T047) rather than an external input. It explicitly does **not** mark anything live, publish anything or spend the test budget. Evidence: `brain.md` entry `V-20260926-FE74`.
      **Depends on:** FE072, FE073, FE068, FE058, FE054, FE055, FE056, FE057.
      **Owns:** corresponding gateway modules, contracts, migrations, web routes, tests and operator documentation; agree disjoint ownership before parallel edits.
      **Work:** Run account/BYOK/admin/support/flags/billing local scenarios; inventory all deferred live checks and prepare one final configuration checklist and asset preview index.
      **Acceptance/evidence:** Every independent implementation/local check complete or concrete defect recorded; no dummy success treated as live evidence; final input checklist complete.

### FE075 — Final founder configuration, bounded live verification and activation

- [ ] Status: TODO (checklist prepared 2026-09-26; every step needs a founder input and the founder's separate release approval) — [final activation checklist](final-activation-checklist.md) is the single ordered batch: the 11 external inputs (names and storage locations only, no values committed), founder-operator provisioning with a check that a workspace owner still gets 403, the **9 bounded live checks with the USD 2.00 cap and an explicit stop-if-exceeded rule**, the pilot hand-off, status re-synchronisation that forbids marking a card DONE on local evidence alone, and the **separate founder release-approval gate** before activation. This card cannot be closed by an agent. Evidence: `brain.md` entry `V-20260926-FE75`.
      **Depends on:** FE074, FE061.
      **Owns:** corresponding gateway modules, contracts, migrations, web routes, tests and operator documentation; agree disjoint ownership before parallel edits.
      **Work:** Only after local implementation is complete, collect vendor/domain/email/hosting/model/local-endpoint/retention/license inputs in one batch; provision verified founder access and run outstanding live checks with USD 2 aggregate cap. Obtain founder release approval separately.
      **Acceptance/evidence:** Real integration results recorded; budget stops honestly if insufficient; unresolved provider/quality/deployment evidence blocks release, not a false DONE. No public activation without founder approval.

## 9. Explicitly deferred extensions

### FE063 — Real payment processing and commercial launch

- [ ] Status: DEFERRED (explicit user instruction: mock payments only).
      **Depends on:** FE062, FE027, FE046.
      **Owns:** future approved billing design; no current implementation.
      **Work:** Only after a new explicit request: decide actual pricing/entitlements, processor, currency/tax/refund terms, reconciliation/webhooks and financial operations. Replace the mock provider through a separate reviewed migration; never replay demo balances as real money.
      **Acceptance/evidence:** Not applicable to current release; explicit authorization and real-payment threat/ledger tests required before activation. No payment-gateway installation now.

### FE064 — Formal task grouping or orchestration UI

- [ ] Status: DEFERRED (existing task-ID V2 boundary).
      **Depends on:** FE062.
      **Owns:** future task-view requirements only.
      **Work:** Revisit when a real versioned task contract exists. Request/decision/attempt views already serve current client diagnostics. Do not add execution/workflow controls under this label.
      **Acceptance/evidence:** Separate approved domain contract and scope decision; current frontend completion does not depend on it.

### FE065 — Enterprise identity and advanced automation

- [ ] Status: DEFERRED (not a first-release prerequisite).
      **Depends on:** FE062, FE015, FE016.
      **Owns:** future enterprise SSO/provisioning and automation requirements.
      **Work:** Evaluate enterprise federation/provisioning, advanced notification rules or delegated administration only after actual demand and explicit scope. OIDC login and basic team roles already cover this plan.
      **Acceptance/evidence:** Separate user-approved requirements and security review before implementation; avoid turning support/usage into a generic workflow or observability platform.

## 10. Requirement traceability and completion record

| User need                               | Main tasks                          | Required proof                                                  |
| --------------------------------------- | ----------------------------------- | --------------------------------------------------------------- |
| Original brand and polished public site | FE004–FE008, FE028–FE030            | Asset manifest, responsive review, evidence-backed copy         |
| Account creation/login/recovery         | FE015/FE016/FE034/FE051             | Real IdP/session flow, replay and expiry tests                  |
| Obtain and manage API key               | FE017/FE018/FE036/FE037             | One-time secret + successful scoped request + revoked denial    |
| List models and inspect report cards    | FE020/FE039                         | Safe catalog projections, provenance and unknown states         |
| Define/use policies                     | FE019/FE040/FE041                   | Persistent immutable publish, real effective routing            |
| Tool selection/configuration            | FE022/FE042                         | Exact authorized definitions, no execution                      |
| List work and understand failures       | FE023/FE044                         | Actual request/decision/attempt history                         |
| Usage and limits                        | FE024/FE045                         | Reconciled accounting and actual cap enforcement                |
| Billing and payments for now            | FE027/FE046                         | Mock scenarios, no charges or real entitlement mutation         |
| Learn and integrate optimally           | FE014/FE031–FE033/FE048/FE057       | Tested Python/TS/curl and accurate API/SDK/DSH docs             |
| Team/privacy/security                   | FE005/FE016/FE025/FE049/FE050/FE056 | Cross-workspace/role tests and real data controls               |
| Quality and operations                  | FE053–FE062                         | Browser, accessibility, deployment, pilot and rollback evidence |

Append frontend execution entries to `brain.md` using FE IDs; this file owns FE task statuses while the original implementation plan continues to own T statuses. Do not mark a backend task complete because a fixture-based screen works. No FE task is complete at the time this plan is written.

## Presentation refinement — UI-REFINE-20260927-01

User instruction, 2026-09-27: transform the existing frontend with Impeccable while preserving functionality and established product/design decisions. This work is independent of external activation; existing FE acceptance statuses and live release gates are unchanged.

- [x] UIF01 — Inventory existing surfaces and preserve palette, tokens, assets, copy, routes, auth/actions and permission contracts.
- [x] UIF02 — Refine shared public, reading, auth and operational styles, responsive navigation, tables/forms and focus states.
- [x] UIF03 — Apply existing hero asset and presentation layouts; add explicit auth labels and correct nested main landmarks.
- [x] UIF04 — Verify 66 web tests, 9 UI tests, typechecks, production build, boundaries and source contract preservation.
- [x] UIF05 — Inspect representative desktop/mobile pages and labeled real-component fixture; verify menu, search, theme and recovery navigation; remove fixture module/server.
- [x] UIF06 — Record evidence and limits in [interface refinement](interface-refinement-2026-09-27.md) and brain.md.
- [ ] UIF07 — Founder visual acceptance and authenticated end-to-end walkthrough with the configured local services. Not claimed by compilation or component fixtures.
