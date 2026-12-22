# Heimdall client experience, design and brand specification

Planning baseline: 2026-09-24. This document specifies the public site, documentation and authenticated client console. It is a proposal for implementation, not a claim that these interfaces exist. Execute through [the dependency plan](implementation-plan.md); inspect [backend readiness](backend-readiness.md) before connecting real actions.

Account/support amendment (2026-09-24): [required account, support and API/storage coverage](account-support-api-map.md) adds email/password signup/signin alongside social login, approved profile fields, customer tickets and a separate platform support inbox. It governs these flows wherever earlier text was less specific. Identity provider still owns credentials and recovery.

## 1. Outcome and boundaries

A developer should understand Heimdall, create an account, establish a workspace and application, select an appropriate policy, obtain a scoped API key, make a successful server-side request, and understand the selected model, visible tools, usage and errors. Returning users should be able to manage access, compare model evidence, version policies, inspect request history and troubleshoot integrations without reading backend source.

The UI serves three linked surfaces:

1. **Public website:** explains the product and routes visitors to a quickstart or signup.
2. **Developer documentation:** public, searchable, versioned explanations and tested examples.
3. **Client console:** authenticated management of a workspace's access and routing configuration, plus operational views of its requests.

This is a client-facing management layer for the existing gateway. Heimdall still does not execute tools, orchestrate agent work, manage prompts or provide a general observability platform. A small routing inspector and usage view are necessary product controls, not permission to build a generic tracing product.

“Task list” becomes **Requests / Activity** for this release. It lists decisions and model invocations, associated attempts and optional caller-reported outcomes. Do not create a task scheduler, task CRUD API, or infer authoritative task IDs: those remain deferred. A future task-group view must await an explicit contract decision. A workspace ID and application ID identify access/configuration resources, not agent tasks.

## 2. Decisions and unresolved inputs

| ID   | Decision                                                                                                  | Status and reason                                                                                                                               |
| ---- | --------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| FD01 | Public website + docs + console in one frontend codebase, separate from the inference gateway             | Proposed; shared navigation/tokens with distinct access boundaries                                                                              |
| FD02 | React + TypeScript + Next.js for browser/SSR presentation                                                 | **Explicitly approved by user, 2026-09-24.** Exact versions pinned during setup; separate from backend migration                                |
| FD03 | Standards-based OIDC identity adapter; provider-hosted email/social login                                 | **Approach explicitly approved, 2026-09-24.** Provider selection remains open; self-hosted compatibility required                               |
| FD04 | Workspace maps to existing tenant; application supplies an enforceable key/policy/config scope            | Proposed; requires backend schema and authorization extensions before UI claims                                                                 |
| FD05 | Owner, administrator, developer, viewer roles                                                             | Proposed least-privilege product roles; do not map every signed-in user to current `isAdmin=true`                                               |
| FD06 | Original restrained identity; routing-line motif and precise typography                                   | Original identity explicitly requested, 2026-09-24; visual details below are proposed for design review                                         |
| FD07 | Billing, payments, limits and usage screens included; payments mocked, no payment gateway                 | **Explicit user scope update, 2026-09-24.** Supersedes the earlier billing-UI deferral; real transactions and commercial launch remain excluded |
| FD08 | Request/decision/attempt activity, not managed tasks                                                      | Required by existing V1 product contract                                                                                                        |
| FD09 | Browser authenticates with sessions; machine API keys are issued once for server-side use                 | Proposed implementation of necessary account/security boundary                                                                                  |
| FD10 | API-driven frontend, no imports of gateway implementation                                                 | Required to preserve modular monolith and later Python migration                                                                                |
| FD11 | Finish existing TS backend, then migrate to Python/FastAPI                                                | Existing explicit user instruction. This plan starts no migration and chooses no new backend runtime                                            |
| FD12 | Public signup initially can be invite-limited; opening paid inference requires readiness and spend policy | Proposed rollout control, not a permanent waitlist product                                                                                      |

A decision may be proposed in this document while its work package is blocked. The framework and OIDC approach are now approved; the specific identity vendor remains an explicit setup choice. Deployment domain, email sender, IdP instance, analytics processor, retention values and public project license are configuration/release decisions, not invented defaults.

## 3. Reference study and how it informs the design

Reviewed public page content on 2026-09-24. Browser visual capture timed out, and Apple HIG/documentation pages returned JavaScript-only shells through text retrieval. Exact pixels, private dashboards and HIG interior guidance were therefore not inspected. The direction below is Heimdall's proposed interpretation, not a claim to reproduce those sites.

| Reference                                                                    | Observed content pattern                                                                                                  | Heimdall adaptation                                                                                                                         |
| ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------- |
| [Apple homepage](https://www.apple.com/)                                     | Clear product names, brief propositions and paired discovery/action links                                                 | One focused proposition per section, a small number of navigation destinations and a clear start action                                     |
| [Apple design portal](https://developer.apple.com/design/)                   | Distinguishes guidelines, reusable resources and learning material                                                        | Separate brand rules, component resources and integration tutorials; preserve a coherent design vocabulary                                  |
| [OpenAI API overview](https://openai.com/api/)                               | Moves from value and capabilities to use cases, operational controls and developer entry points                           | Explain model routing, show a real request path, present coding/chat/RAG use cases, then connect to docs/signup                             |
| [OpenAI API docs](https://developers.openai.com/api/docs/)                   | Search plus sections for getting started, concepts, SDKs, models and API reference; machine-readable documentation access | Task-oriented onboarding, separate conceptual guides and reference, stable deep links, searchable docs and generated machine-readable index |
| [OpenAI quickstart](https://developers.openai.com/api/docs/quickstart)       | A dedicated first-use path alongside broader documentation                                                                | One tested route from obtaining credentials to a verified response; Python examples first, TypeScript and curl alongside                    |
| [OpenAI API reference](https://developers.openai.com/api/reference/overview) | Dedicated reference surface distinct from conceptual learning                                                             | Reference generated from complete operations, including authentication, bodies, errors and streaming events                                 |

Avoid copying logos, illustrations, page copy, proprietary font files or product-specific controls. Use Apple/OpenAI as structure references, not as an implied endorsement. Public marketing claims must come from Heimdall's own evidence. Neither a sample model card nor a synthetic demo establishes cost savings, quality non-inferiority or production uptime.

## 4. Brand brief and asset specification

**Name:** Heimdall, consistent spelling and capitalization. **Category:** model gateway with optional tool selection. **Proposed headline:** “The right model for the work.” **Supporting copy:** “Route requests to eligible models, control which tools they see, and keep cost and quality requirements in view.” **Primary CTA:** “Start building.” **Secondary CTA:** “Read the docs.” Use “Create account” only where the destination is available; never a dead signup link.

Tone is direct, calm and technically precise. Say “estimated cost,” “measured on this workload,” “unknown capability,” “request failed” and “policy rejected this candidate.” Avoid “perfect intelligence,” “instant,” “guaranteed savings,” or an unexplained universal intelligence score. Explain constraints where a user makes a decision, not throughout marketing copy.

**Visual concept:** a path entering a narrow gateway and branching to several destinations, with one path emphasized. The concept expresses routing and choice without a helmet/mascot, stock robot, galaxy or glowing AI orb. The mark must work as a plain monochrome glyph at favicon size. Brand review chooses from two original vector sketches before production exports; this document does not pretend the logo exists.

### Proposed tokens

| Role                  | Light theme candidate                               | Dark theme candidate | Rule                                                                             |
| --------------------- | --------------------------------------------------- | -------------------- | -------------------------------------------------------------------------------- |
| Canvas                | `#FAFAF7`                                           | `#111714`            | Warm neutral, low distraction                                                    |
| Surface               | `#FFFFFF`                                           | `#1A231E`            | Tables/forms have distinct surfaces                                              |
| Primary ink           | `#18231D`                                           | `#F2F5F0`            | Strong text hierarchy                                                            |
| Secondary ink         | `#526158`                                           | `#B5C0B8`            | Must pass contrast against its actual surface                                    |
| Action/accent         | `#165B44`                                           | `#87D2B2`            | Reserved for interaction and the selected route                                  |
| Border                | `#DCE3DC`                                           | `#35443B`            | Decorative borders may be subtle; controls retain sufficient contrast            |
| Warning/error/success | Semantic tokens, verified during design-system task | Theme-specific       | Always pair color with text/icon; never reuse accent alone to distinguish status |

Typography proposal: IBM Plex Sans for display/body and IBM Plex Mono for code, with a licensed subset packaged locally. [IBM's source repository](https://github.com/IBM/plex) is the font-source reference; verify and preserve the exact release license when bundling. No Apple font extraction. Fallbacks must preserve legibility while fonts load.

Use a 4 px spacing foundation: 4/8/12/16/24/32/48/64/96. Marketing is spacious; console pages prioritize readable tables and efficient scanning. Marketing heading approximately 48–72 px desktop and 34–44 px mobile, console title 28–32 px, body 16 px, data/code 13–14 px; final responsive values are tested, not rigid screenshots. Use tabular numerals for cost and usage. Controls generally 40–44 px high. Shapes are restrained: 8–12 px control/card radius; do not put every paragraph in a card.

Animation explains changes, normally 120–180 ms; an optional single routing illustration can use a slow transition. Honor reduced motion, avoid scroll interception and never make users wait for an animation to act. No autoplay background video required.

### Asset deliverables and ownership

| Proposed path                 | Required contents                                                                                | Acceptance                                                            |
| ----------------------------- | ------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------- |
| `design/brand/brand-guide.md` | Naming, message hierarchy, voice, color/type usage, clear space and minimum sizes                | Explicit version/owner and approved direction                         |
| `design/brand/source/`        | Editable original vector mark and wordmark                                                       | Originality/provenance recorded                                       |
| `design/brand/exports/`       | SVG light/dark/mono mark, horizontal wordmark, 16/32 favicon, 180 touch icon, 192/512 app assets | Correct viewboxes, no embedded external resources or raster upscaling |
| `design/tokens/`              | Semantic colors, spacing, type, radii, elevation and motion source                               | Machine-readable, light/dark pairs, contrast checks                   |
| `design/illustrations/`       | Routing diagram, empty-state glyphs, integration illustrations                                   | Text alternatives and static reduced-motion versions                  |
| `design/social/`              | Open Graph template and exported site/docs images, 1200×630                                      | Legible crop and no unearned numerical claims                         |
| `design/assets-manifest.json` | Source, creator, license, permitted use, checksum and export version for each asset              | No undocumented third-party art or fonts                              |
| `content/brand-copy.md`       | Headline/CTA glossary, error/support tone, welcome/invite copy                                   | No provider-secret or commercial claims in examples                   |

## 5. Information architecture and page contracts

Public navigation: Product, Models, Docs, Self-host, Sign in, Start building. Console navigation uses workspaces/applications plus the operational areas below, including Billing. Mock plan/pricing previews belong to the labelled demo; public pricing must not advertise invented commercial offers. No empty Pricing link.

| Surface / proposed URL                                                 | User goal                                    | Main content and action                                                                                                   | Required backing                                                                             |
| ---------------------------------------------------------------------- | -------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| `/`                                                                    | Understand value                             | Proposition, route illustration, concise features, use cases, real quickstart link, FAQ, final CTA                        | Approved copy/assets; no dependency on live inference                                        |
| `/product` and `/use-cases/{coding,chat,rag}`                          | Decide fit                                   | Flow, boundaries, tool responsibility, tested integration examples                                                        | Capability matrix and docs                                                                   |
| `/models`                                                              | Explore published support                    | Curated public catalog; filters for provider/modality/context; evidence status                                            | Separate public projection, no tenant records                                                |
| `/self-host`                                                           | Run own instance                             | Requirements, private install instructions, version/health and configuration guide                                        | Rehearsed distribution status; no unverified package-install promises                        |
| `/trust`, `/support`, `/changelog`, `/status`                          | Understand operations                        | Actual data controls, support paths, release notes and sanitized status                                                   | Operator-maintained sources, no compliance certification invented                            |
| `/signup`, `/login`, `/auth/callback`, `/account/recovery`             | Access account                               | Selected identity flow, recovery and actionable errors                                                                    | Identity/session system; provider UX where appropriate                                       |
| `/onboarding`                                                          | Reach first success                          | Workspace → application/profile → policy/readiness → key → local request → result                                         | Real provisioning and data-plane readiness                                                   |
| `/app/:workspace/overview`                                             | Know next step                               | Onboarding progress or actual usage summary, recent failures, integration links                                           | Session-scoped read APIs                                                                     |
| `/app/:workspace/applications`                                         | Isolate integrations                         | Application/profile, policy binding, environment label, key scope, archive                                                | Enforced application identity; labels alone are not isolation                                |
| `/app/:workspace/keys`                                                 | Manage machine access                        | List metadata, create, one-time secret reveal, rotate, revoke                                                             | Scoped lifecycle API and audit trail                                                         |
| `/app/:workspace/models` and `/:candidate`                             | Choose eligible candidates                   | Eligibility reasons, provider/config identity, evidence, prices/date, allowed comparison                                  | Tenant-filtered model projection and policy context                                          |
| `/app/:workspace/policies` and `/:policy/version/:version`             | Control routing                              | Draft form/JSON, inherited restrictions, validation, diff, publish, version history                                       | Immutable policy versions and real publication                                               |
| `/app/:workspace/tools`                                                | Manage tool definitions                      | Versioned authorized catalogs, schema validation, essential/bundle metadata, import/export                                | New tool-library store; caller still owns actual authorization/execution                     |
| `/app/:workspace/playground`                                           | Understand/test one invocation               | Route-only preview or explicit live run, policy/application selection, optional tools, code export                        | Session-to-gateway bridge, deadlines and budgets                                             |
| `/app/:workspace/activity` and `/:decision`                            | Diagnose a request                           | Filterable requests, selected/actual model, attempts, outcome, errors, usage certainty                                    | Durable history/read projection; no fabricated task group                                    |
| `/app/:workspace/usage`                                                | Understand spend/limits                      | Input/output/reasoning totals, confirmed/estimated/uncertain cost, filters, export                                        | Tenant-scoped aggregates and provenance                                                      |
| `/app/:workspace/billing` and `/billing/{plans,payments,statements}`   | Understand the planned commercial experience | Demo plan selection, mock checkout/top-up, simulated balance, payment history, sample statements and plan-change outcomes | Isolated mock billing backend; permanent demo labels; no payment processor or real card data |
| `/app/:workspace/integrations`                                         | Connect an application                       | Python/TS/curl, compatibility matrix, DSH connector wizard, self-host notes                                               | Verified examples and package/release status                                                 |
| `/app/:workspace/settings/{general,members,security,data,connections}` | Administer workspace                         | Membership/roles, session controls, data retention/export/delete, connection readiness                                    | Management APIs and permission checks                                                        |
| `/docs/*`                                                              | Learn or troubleshoot                        | Quickstart, concepts, how-to guides, reference, recipes, errors                                                           | Versioned content + generated operation contracts                                            |

Every screen specifies loading, empty, normal, partial, stale, forbidden, validation-error, network-error and unavailable-feature states. Empty usage is not zero cost if accounting is unknown. Deep links survive reload. Filter state is encoded in URLs without secrets or prompts. Old IDs yield scoped not-found responses, not accidental cross-workspace hints.

## 6. Core journeys and behavioral acceptance

### New developer: landing to first response

Public page → quickstart or signup → verified identity → idempotent workspace bootstrap → first application (coding/chat/RAG) → suggested eligible policy → readiness check → scoped key creation → one-time copy → server-side Python example → actual request result → activity entry. Offer TypeScript/curl tabs and environment-variable instructions. Do not place a permanent API key in browser example source, local storage, analytics or URLs.

Readiness must separate account ready, policy valid, catalog available, quality evidence available, provider configured and inference available. A real model record without measured eligibility is not “ready.” If inference is unavailable, onboarding can save configuration and offer a clearly labelled synthetic walkthrough; it cannot record a completed live first request.

Route-only preview invokes no completion model but can invoke a metered classifier. Label it “Route preview — no completion call; classification may incur cost.” A fully free simulation uses fixture data and is labelled as such. “Run” makes an actual authorized invocation under displayed limits, streams output, offers stop and reports possible post-cancellation charges accurately.

### API-key lifecycle

Create asks for name, application/environment scope, allowed actions and optional expiry within workspace constraints. Backend generates secret, stores only a hash, returns secret once, and exposes a separate public key ID/prefix. The create response and reveal view are noncacheable. Display a concise copy/store instruction; dismissing loses access to the secret. Losing the response is a recoverable unknown-result state: list metadata and revoke/recreate, not an unsafe retry that creates unlimited keys. Rotation creates a new key and lets an authorized user set overlap/revoke the old key. Revocation immediately blocks new requests and records the actor; treatment of in-flight requests is an explicit documented policy.

Never ask users to paste provider keys into the general playground. Bring-your-own-provider credentials require a separately reviewed encrypted-secret intake path; current environment-variable references support operator-managed configuration only.

### Billing, payments, limits and usage

The user approved these screens with **mock payments only**. Include plan comparison, current plan, mock plan change/cancellation, mock credit top-up/checkout, payment history, payment failure/retry, sample downloadable statement and balance breakdown. Use a deterministic `MockBillingProvider` port with explicit success, declined, pending, duplicate and cancelled scenarios. Use canned payment-method tokens such as “Demo payment method”; do not collect card numbers, CVVs or bank details, install a processor SDK, send payment emails or create financial transactions.

Persist demo billing state in its own workspace-scoped sandbox ledger. Replay-safe operation IDs prevent double demo credits; plan changes and balance changes are auditable. Every relevant page/export says “Demo billing — no charge.” Amounts, allowances and plan names are clearly illustrative configuration, not approved prices. A mock successful payment must never credit a production wallet, widen enforced invocation caps or imply an actual paid entitlement. Production billing endpoints remain disabled until a separately authorized real-payment project.

Usage and limits are different: show actual measured usage when available, label source and freshness, and bind configurable limits to real server enforcement. If a demo usage scenario is selected, keep it visibly separate from live data. Missing data stays unknown. Historical balance and sample statements cannot be used as financial invoices. Real launch pricing, tax treatment, refund policy and processor choice are future decisions; they do not block the requested mock screens.

### Policies and model evidence

Policy defaults explain profile, candidate allow/deny, pin/fallback, quality reference, regression tolerance, reliability, latency, context, egress for completion/classifier, budget/deadline and tool behavior. Forms cannot relax inherited platform/workspace constraints. Use exact decimal strings for money and validate server-side. Drafts, published immutable versions and active bindings are distinct. Publishing previews a diff and affected applications; concurrency uses a revision precondition. Rollback rebinds a known prior valid version or creates a new version according to the server contract; no edits to historical evidence.

Model comparisons show unknown/verified/unsupported per capability; context/output limits; effective price units/date/currency; evidence source/workload/sample size/time; declared versus measured performance; currently eligible versus why rejected. Do not reduce these to one “intelligence” score. Public and workspace projections are different APIs. Provider configuration and model identity remain distinguishable.

### Tools and requests

Tool catalogs contain metadata and schemas, not executable code. Import validates size/depth/duplicate IDs, bundles, essential tools and unsupported schema features. Saved libraries expand into an authorized request payload; saving a library never grants execution rights. Preview shows selected and omitted definitions/reasons. Raw tool results and prompt content are absent from history by default; their optional retention needs an explicit policy and separate access checks.

Request detail shows decision → one or more actual attempts → usage/outcome. Distinguish routing rejection, classifier degradation, provider failure, interruption after content, cancellation and uncertain execution. Never offer automatic “retry” for an uncertain paid result without explaining its semantics; reuse idempotency only where the server contract proves it safe. Do not show guessed cost savings without a valid matched baseline.

## 7. Architecture and contract boundary

The frontend speaks versioned HTTP contracts. With the approved Next.js stack, server-side rendering and an optional thin same-origin session adapter belong to `apps/web`; they do not own policy evaluation, tenant authorization, invocation accounting or persistence rules. Keep these in the gateway's modules through a new management/session interface. Do not insert a second independent business backend into frontend server actions. Future Python migration swaps the gateway implementation under the same tested contracts.

Proposed layout using the approved FD02 stack:

```text
apps/web/                    public site, docs renderer, account and console UI
packages/ui/                 accessible shared components and semantic tokens
packages/console-contracts/  management DTOs/OpenAPI; separate from inference DTOs
packages/console-client/     typed management transport, no gateway internals
content/docs/                authored conceptual/task documentation
content/site/                public copy and release notes
design/                      brand sources, exports, tokens and decisions
tests/web-e2e/               browser journeys and permission tests
docs/frontend/               this specification, plan and readiness evidence
```

One gateway deployable remains the backend modular monolith. Add identity/access use cases and management read/write adapters there, using accepted current runtime until the separately planned migration. A browser session is a human principal; an API key is a machine principal. Their permission checks converge on common authorization rules without storing a tenant-wide administrator key in a browser or frontend environment as a universal bypass.

```mermaid
flowchart LR
  Visitor[Visitor] --> Public[Public site and docs]
  Developer[Authenticated developer] --> Console[Client console]
  Console --> Session[Same-origin session interface]
  Session --> Identity[Selected OIDC provider]
  Session --> Management[Gateway management modules]
  Management --> DB[(Module-owned PostgreSQL data)]
  Console --> Bridge[Authorized live-preview bridge]
  Bridge --> Gateway[Existing routing and invocation pipeline]
  Gateway --> Providers[Completion provider and classifier]
  Application[Client server with scoped API key] --> Gateway
```

Proposed management namespace is `/console/v1`, distinct from existing `/v1` inference endpoints. Sessions/login paths can live under `/auth`. Exact operation schemas are FE010 outputs. Minimum resource groups: current user/session; workspaces/members/invitations; applications; keys; policy drafts/versions/bindings; catalog projection/detail; tool-library versions; connection readiness; request history/attempts/outcomes; usage/limits; audit events; retention/export/deletion. Every list uses bounded cursor pagination, allowlisted filters, stable ordering and tenant/application authorization. Do not expose direct SQL tables.

Idempotent bootstrap is transactional. Roles are checked for every object read/write, not just navigation visibility. Mutations use anti-CSRF protections for cookie sessions, origin validation, reauthentication for critical access changes, and optimistic concurrency where needed. Use secure HttpOnly session cookies and session rotation/revocation; keep long-lived credentials out of browser storage. These choices follow the [OWASP session guidance](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html); exact lifetime/provider details are implementation decisions with tests.

## 8. Documentation content system

Create public documentation from two sources: authored Markdown/MDX restricted to trusted repository content, and generated reference from complete operation schemas. Do not compile arbitrary customer MDX or tool schemas into executable frontend/server code. API components plus endpoint summaries are not a complete reference. A CI check must detect operation/schema drift.

Navigation and required chapters:

| Group             | Required pages                                                                                                                                                                                                                                    |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Start             | What Heimdall does; hosted quickstart; self-host quickstart; account and API keys; first Python request; TypeScript/curl alternatives                                                                                                             |
| Concepts          | Candidates/configs; report-card evidence; policy floors; coding continuity; invocation profiles; optional selected tools; budgets/deadlines; expected vs observed/uncertain cost                                                                  |
| Guides            | Configure an application; choose/compare models; create/validate/publish a policy; rotate/revoke keys; import a tool catalog; preview a route; stream/cancel; provide outcomes; inspect failed requests; understand usage/limits and mock billing |
| API reference     | Auth; native route; invocation modes; selected tools; models; outcomes; compatibility endpoints; session/management API; schemas; events; errors; pagination; idempotency and limits                                                              |
| SDKs              | Python sync/async and TypeScript; installation status/version matrix; cancellation; error handling; examples; no automatic hidden retries                                                                                                         |
| Integrations      | Coding agents and DSH supported boot path; ordinary chat; RAG context supplied by caller; OpenAI-compatible subset and rejected fields; local endpoint setup                                                                                      |
| Operate           | Provider/classifier egress; account security; data retention; quotas/budgets; deployment; backup/restore; readiness; support and redacted diagnostic bundle                                                                                       |
| Reference history | Changelog, deprecations, compatibility/version support and migration notes; backend migration does not silently change client contracts                                                                                                           |

Every guide declares audience, prerequisites, smallest working example, expected output, common failure recovery, related reference and last verified version. Examples default to Python, preserve a user-selected language, and use placeholders/environment variables for keys. They must work with actual package distribution: until packages are published, use the verified local tarball/wheel/repository route and label it accordingly. No fake `pip install` or npm availability claim.

Search indexes public docs only, includes synonyms such as report card/model profile and task continuity/request activity, supports keyboard navigation and clear no-result states. Provide breadcrumbs, page TOC, copy code with confirmation, source/edit link when public, version marker, and stable anchors. Generate sitemap, canonical URLs, Markdown exports and `llms.txt`; exclude private pages. Track broken links and stale screenshots in CI. Docs search and public telemetry never ingest private console requests.

## 9. Accessibility, performance and operational quality

Target WCAG 2.2 AA with explicit keyboard, focus, form-error, accessible-authentication, contrast and reflow checks; automated scans supplement manual keyboard/screen-reader tests. Normal text aims for 4.5:1 contrast, large text 3:1; meaningful UI boundaries/focus require appropriate nontext contrast. Permit zoom and password-manager/paste workflows. Use proper table semantics and provide tabular alternatives for charts. Test the [W3C criteria](https://www.w3.org/WAI/WCAG22/quickref/) against actual rendered screens; token hex values alone do not prove compliance.

Initial web-performance acceptance targets: p75 LCP ≤2.5 s, INP ≤200 ms, CLS ≤0.1 where field data exists; laboratory checks are labelled proxies until sufficient traffic exists. These thresholds follow [Web Vitals](https://web.dev/articles/vitals). Proposed project budgets: initial public JS ≤200 KB gzip and console shell ≤300 KB gzip before optional editors/charts; justify exceptions with measured impact. Lazy-load schema editors/charting. Marketing/docs must render meaningful HTML; app failures must not blank the entire shell.

Use no-store for secret/session responses, tenant-aware data caches and cache clearing on logout/workspace change. Public model/pricing snapshots have timestamps and refresh rules. Stream disconnect/route change cancels work where supported and reports uncertain billing; browser retry libraries must not silently retry invocation mutations. Error telemetry includes safe request IDs, version and category, not keys, prompts or model outputs.

## 10. Release evidence

Do not mark the frontend ready merely because pages render. Required proof: a fresh account reaches a genuine authorized first request; a revoked key fails; a second workspace cannot read the first; a policy publish persists and constrains routing; activity/usage reflect actual attempts; cancellation and duplicate submission are handled; Python/TS examples reproduce the displayed result; accessibility and deployment rollback checks pass.

A public informational/docs preview can ship independently when accurate and authorized, without enabling live inference. A client-console beta requires management APIs and security tests. A live inference launch additionally requires real production composition, eligible measured model data, provider credentials/spend controls, outstanding backend release evidence and publication/license decisions. Keep those stages distinct in UI and in `brain.md`.

Latest scope amendment: [platform controls and final activation](platform-control-and-activation.md) supersedes earlier operator-only provider credentials and early external-input blockers. Default BYOK, full platform dashboard, scoped feature controls and final activation are required.
