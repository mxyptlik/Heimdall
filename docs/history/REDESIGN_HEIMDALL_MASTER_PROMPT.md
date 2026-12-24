# Heimdall — complete frontend redesign and copy implementation prompt

You are the coding agent implementing the next Heimdall frontend. Work in this existing repository. Read its code and records, preserve the working product, and complete the redesign described below. This is an implementation assignment, not a request to stop after an audit, propose a few concepts, or polish only the homepage.

The founder has approved the direction and scope below. Continue through every ready task without waiting for a “continue” message. Ask only about a material decision that the approved brief and repository cannot resolve; continue independent work while an answer is pending. Never turn missing live provider credentials, production email delivery, deployment details, or publication approval into blockers for building and testing the interface locally.

## 1. Approved brief and authority

The product name is **Heimdall**. The founder wants an expressive, premium identity: warm neutrals, orange or violet accents, distinctive typography, sculptural graphics, and highly immersive public pages with richer 3D and scroll-linked motion. Green is rejected. The current typography, excessive enclosing boxes, spacing, boring authentication pages, and literal Markdown-looking documentation are rejected. A previous visual refinement preserved these choices; this assignment expressly replaces that visual direction.

Design the public site to explain and sell the actual product. Make documentation excellent for developers. Make the console and administrator dashboard clear, credible tools for getting work done. Use the **Impeccable skill throughout**, including the shared primitives from which individual components are composed. Preserve functionality, permissions, accepted domain decisions, and the existing approved implementation stack.

Read, in this order:

1. Root AGENTS.md and apps/web/AGENTS.md. Before using Next.js APIs, read the relevant installed guides under apps/web/node_modules/next/dist/docs.
2. brain.md, CONTEXT.md, docs/implementation-plan.md, docs/system-design.md, docs/decision-answers.md, docs/build-handoff.md, and docs/v2-backlog.md.
3. docs/frontend/implementation-plan.md, docs/frontend/decisions.md, docs/frontend/screen-operation-storage-register.md, docs/frontend/outstanding-work-register.md, and the current review records under docs/reviews. Resolve the actual filenames if one has changed.
4. docs/frontend/copy-and-redesign-audit-2026-09-27.md, delivered with this prompt. Its observations are a starting point: recheck the current files before changing them.
5. The actual page files, components, server actions, shared UI package, docs generator, contracts, SDK implementations, and relevant tests. Read all user-facing copy, not just the landing page.
6. content/brand-copy.md; design/brand/brand-guide.md; the token masters and asset manifests; the local startup/environment guides; and output/pdf/heimdall-model-catalog-source-of-truth.pdf when describing catalog readiness.

Latest explicit founder instructions supersede older aesthetic instructions. Actual verified code and contracts constrain capability claims. An old completion label or a green test suite does not prove that a feature works live or that a snippet is correct. Record contradictions, investigate them, and correct presentation and frontend wiring within this assignment. Do not silently broaden domain scope to make a claim true.

Preserve unrelated dirty work. Inspect git status first; do not reset, discard, mass-format, delete, or overwrite work you did not create. Do not commit, push, deploy, publish packages, send real notifications, or run paid inference unless separately authorized. Keep the existing TypeScript gateway; the Python/FastAPI migration is a later assignment. Keep React, TypeScript, and Next.js for this frontend. Adding a justified frontend motion/rendering library is different from replacing the application stack, but still record the dependency and rationale.

## 2. Product truth to preserve and explain

Heimdall is a model gateway. It selects and invokes an eligible model and can select a filtered set of authorized tools for the caller. It does **not** execute those tools. The calling application or agent owns its agent loop, history, retrieval, tool execution, permissions, and side effects.

Explain the customer benefit in concrete terms: connect the application to a gateway, constrain routing with a policy, use model capability and quality evidence to remove unsuitable candidates, then choose using expected total cost among eligible candidates, subject to the implemented retention rules. Avoid claiming that the globally cheapest model is always suitable, or that quality, savings, intelligence, or speed is guaranteed.

The initial coding-agent integration is DeepSeek Harness. Heimdall can also serve chat and RAG applications; tool selection is optional. RAG does not inherently require exposing retrieval tools to the gateway. Distinguish native Heimdall SDK requests from the OpenAI-compatible interface and verify which features each supports.

The semantic/classifier engine is replaceable, with Jev as the initial adapter. Classification supplies decision features; it does not by itself certify model quality or replace policy enforcement and the catalog. Do not imply that every classifier is already integrated or that giving Jev a benchmark score establishes production eligibility.

For coding continuity, retain the current model by default where the implemented continuation rules apply. Uncertain task continuity retains by default. Explain the actual reconsideration controls rather than promising a model switch on every agent iteration. Formal task IDs, compound-task splitting, the deferred rerouting scheme, complexity prediction, goal definition, parallel speculative model races, response caching, tool execution, and agent planning remain outside this redesign's scope.

BYOK is the default funding path. A customer connects a supported provider credential or endpoint through the implemented connection flow. Platform-funded access is a separate entitlement and budget path; it is not an automatic fallback when the customer's provider fails. Verify supported adapters before naming them as usable. OpenRouter metadata availability is not proof that a native provider integration works.

Billing is currently simulated. Demo checkout, balances, and statements must remain visibly distinguishable from real payments and real inference funding. Do not add a payment processor, invent plan prices, or represent demo funds as spendable production credit.

Model profiles need identity/version mapping, declared capabilities, modality and context requirements, prices with units, quality evidence, latency/reliability evidence, provenance, and freshness. The approved evidence approach combines OpenRouter catalog/pricing, official provider documentation, held-out coding evaluations, and public benchmarks as supporting evidence. Artificial Analysis is optional enrichment with its own access and permitted-use constraints. The current fixtures and unresolved live catalog work must remain explicit. Unknown or stale data is not zero, supported, certified, or live.

The current password flow stores password credentials using salted hashes; the application also supports the implemented Google/OIDC flow. Verification and recovery OTP delivery is temporarily to server logs in development. Do not promise a sent email if no email delivery exists, expose OTPs in the browser, or present development log delivery as production-ready. Platform administrators are authenticated, verified accounts explicitly granted platform access; ordinary verified users do not become administrators.

## 3. Impeccable is mandatory, and what that means

Impeccable is a design skill and workflow, **not a React component library**. Do not invent imports such as ImpeccableButton, ImpeccableTooltip, or “3D.js.” Build real accessible components in the existing shared UI package and frontend component structure; apply Impeccable guidance to their typography, hierarchy, interaction, states, motion, and finish.

Locate and read the installed impeccable:impeccable SKILL.md. In the reviewed machine it is at C:/Users/User/.codex/plugins/cache/openai-curated-remote/impeccable/4.3.1/skills/impeccable/SKILL.md. Resolve the installed path on your machine rather than assuming that version and location are portable. Follow its runtime and reference instructions exactly.

Run its context launcher once per session from the repository with a named target such as apps/web/src/app/page.tsx. On Windows use the skill's .cmd launcher when required. If it fails, send the prescribed fallback message before the next tool call: “Context loading did not run; I’ll read the existing project context directly.” Read existing context directly and continue permitted work; do not claim the launcher succeeded or invent missing context.

This is a **replacement visual world**. Use the installed new-work reference and its concept-seed workflow before writing UI. Establish one coherent direction that honors the already pinned warm-neutral/orange-or-violet brief. Do not return to green or ask the founder to reselect preferences already answered. If PRODUCT.md is missing, follow the skill's init instructions using verified project context; if DESIGN.md exists, replace the superseded visual specification as the redesign requires, retaining a decision record. Do not run unrelated doctor/drift repair as a side effect.

Use these surface modes:

| Surface                                                            | Impeccable mode | Success                                            |
| ------------------------------------------------------------------ | --------------- | -------------------------------------------------- |
| Landing, product, public model explanation, self-host introduction | Persuade        | Understand value and choose a meaningful next step |
| Documentation, legal notices, support explanations, changelog      | Read            | Find, understand, and apply information            |
| Signup/signin, onboarding, console, administrator operations       | Operate         | Complete the task accurately and efficiently       |

Read craft-floor immediately before the first UI edit. Use the relevant typeset, layout, colorize, clarify, animate, onboard, harden, adapt, audit, optimize, and polish references at the stages where they apply. This is not a demand to run every command once for every button. A shared primitive must satisfy the relevant guidance, and each page must be composed deliberately. Use the skill's finish handoffs where required, with a factual packet of the brief, paths, acceptance criteria, and evidence. Respect current delegation rules and concurrency limits.

Build a complete milestone before inspecting it. Batch desktop and mobile inspection, fix identified defects in one batch, and confirm with at most one further round for that milestone. Do not spend the assignment in repeated microscopic screenshot/polish loops. Functional failures introduced by later changes still require correction and appropriate verification.

Impeccable live variant selection is optional. The founder asked for a completed redesign, not an overlay tool demonstration. Do not weaken CSP, add broad unsafe-eval allowances, or depend on a live picker to ship the interface.

## 4. Replacement design system and brand assets

Create a short committed visual concept before coding. It must specify the reading experience, public-site composition, console density, authentication treatment, color roles, type pairing, icon language, motion grammar, and a recognizable visual idea tied to model routing. Do not produce an ordinary developer template with a different accent color.

Use warm off-white/stone surfaces, charcoal ink, and one primary orange or violet accent, with the other available in a deliberately bounded supporting role if useful. Give the dark theme equivalent care. Remove the old green from navigation, CTAs, marks, tinted text, illustrations, focus rings, status tokens, and social assets. Preserve status meanings through icons, labels, and accessible non-green colors. Check contrast rather than assuming an attractive palette is readable.

Choose distinctive, legible typography with clear display, body, UI, and code roles. Avoid using a generic sans font at arbitrary sizes everywhere. Document licensing and font sources, ship appropriate subsets/local files where possible, and provide reliable fallbacks. Do not add unlicensed binaries or break offline/local builds by requiring an uncontrolled runtime font fetch. Keep reading text comfortable, tables precise, and code aligned.

Build tokens for color, semantic state, font roles, type scale, spacing, widths, radii, elevation, borders, focus, layering, and motion. Update both design masters and delivered CSS consistently; preserve or repair provenance/hash checks. Remove dead overrides and duplicated magic values rather than stacking another global stylesheet over the old identity.

Use open composition on marketing pages: generous but intentional spacing, strong hierarchy, editorial section transitions, varied content rhythm, and graphics integrated into the page. Do not enclose every paragraph, feature, heading, and illustration in a rounded card. Operational tables, forms, menus, and dialogs can use appropriate boundaries. “Fewer boxes” is not permission to remove necessary grouping or destroy scanability.

Rework the existing mark/wordmark presentation into the new identity where appropriate. Keep the name Heimdall. Deliver matching light/dark, compact, favicon, application icon, and social-share assets. Update source and exports, frontend references, alt text, dimensions, manifests, checksums, and brand guide. Remove stale green assets from active references, and retain history only where useful. Use original assets or documented licensed sources; do not copy OpenAI's or Apple's identity, logo, or trade dress.

Prefer a real, coherent sculptural routing graphic to decorative stock AI imagery. If the idea uses Three.js or another renderer, justify it and implement a meaningful scene with a static fallback. Authored geometry and an actual interactive graph are acceptable; do not disguise a pile of gradients as a commissioned illustration or fabricate an asset-generation result. If a raster asset is genuinely required and the environment lacks generation, document the precise missing asset and continue all independent work. Do not claim that a pure coding agent generated an image through an unavailable tool.

## 5. Motion, 3D, and interaction requirements

The public site should be immersive. Give it an identifiable narrative: a request enters, constraints narrow the candidate set, an eligible model is selected, optional permitted tools are identified, and the application receives the response and decision context. Tie a sculptural scene or scroll-linked sequence to this explanation. Text and headings must remain actual HTML.

Motion should express changes and cause/effect rather than decorate every pixel. Use native scrolling with progressive enhancement; avoid scroll hijacking, mandatory drag-to-read, forced autoplay audio, or long entrances that hide the primary CTA. A demonstration must be labeled illustrative and operate deterministically without provider calls, secretly sending prompts, or fabricating live analytics.

Use polished button press/hover/focus feedback, menu/dialog transitions, copy confirmation, field validation feedback, loading states, and meaningful chart/tooltips. Every interaction must also work through keyboard and touch. Tooltips supplement visible labels; they must not contain information essential to completing a task.

Lazy-load heavy graphics on public routes only. Keep WebGL and scroll animation out of documentation and operational route bundles unless a measured, specific need justifies them. Cap pixel ratio and scene complexity, pause offscreen/hidden scenes, avoid continuous unnecessary React rerenders, clean up listeners and resources, and handle context loss. Respect reduced-motion settings with a well-designed still/stepwise fallback, and handle WebGL unavailable, low-power devices, no JavaScript, and network failures gracefully.

Do not reduce documentation readability or administrator responsiveness to achieve public-site spectacle. Preserve the same family resemblance through color, type, details, and motion restraint on those surfaces.

## 6. Copy system: every surface and every state

Inventory and rewrite all user-facing strings: page headings and body, navigation/footer, labels and helper text, validation, server-action messages, notifications, tooltips, empty/loading/error/permission states, metadata, image alt text, documentation, support text, and relevant transactional email templates. Avoid editing machine-readable error codes, API identifiers, provider names, schema property names, IDs, and stored enum values as if they were marketing copy.

Write in clear, confident language for AI application builders. Explain benefits first, then the mechanism and the next useful action. Use “workspace,” “application,” “policy,” “provider connection,” and “model profile” consistently, with short first-use explanations. Avoid unnecessary internal language such as task-card IDs, “projection,” “console-plane,” or unexplained “certainty.” Translate certainty into its practical billing meaning while retaining the technical value where useful.

Public copy must sell routing control and cost-aware selection without inventing percentages, benchmark rankings, response-time guarantees, testimonials, enterprise customers, security certifications, plan prices, or live availability. Do not make “mock,” “blocked,” or engineering disclaimers the headline of every page. Put precise readiness limitations near the relevant action and expand details where a developer needs them. Do not conceal those limitations either.

Use a claims register in content/brand-copy.md: claim, surface, supporting code/document/evidence, scope, and review date. Examples of credible claim direction: “Give each request a suitable model,” “Set the requirements. Let routing handle the candidates,” and “Use your provider credentials.” These are directions, not immutable approved slogans. Qualify them where the actual implementation requires it.

Examples must use current API fields. Keep visible code compact but complete enough to run. Provide explanation and failure handling in the corresponding guide. Installation commands must distinguish source checkout, locally packed artifacts, and a future registry release. A dummy hosted URL or package destination is allowed only as clearly configured illustrative information; it must not look like an existing service or published package. Prefer verified local commands until publication is real.

Legal pages need careful treatment. Improve structure and readability, but do not invent approved legal terms, retention promises, jurisdiction, company details, or compliance obligations. Draft text is a draft until the founder approves it. Keep unavailable notices honest and publish no invented policy. A private support-notification email is not automatically approved as a public contact address.

## 7. Required surface coverage

The reviewed repository has 38 page source files. The dynamic legal and docs routes cover multiple URLs. Reinventory the checkout, record any additions, and cover every route below plus shared layouts and system states.

| Route / group                                    | Required outcome                                                                                                                                                                                                                 |
| ------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| /                                                | Product-led landing: clear hero, animated routing story, benefits, coding/chat/RAG use cases, credible SDK preview, concise FAQ, and meaningful calls to action                                                                  |
| /product                                         | Clear responsibilities, routing mechanism, policy requirements/caps, continuity, optional tool filtering, and evidence; no contradictory quality-floor claims                                                                    |
| /models                                          | Attractive explanation of model profiles, evidence, capabilities, provenance, and selection; real public-safe data only if an actual endpoint supports it; otherwise an honest useful catalog state and clearly labeled examples |
| /self-host                                       | Coherent source-based setup, actual prerequisites, deployment boundaries, configuration links, and true distribution/license status                                                                                              |
| /setup                                           | Guided getting-started path with Python/TypeScript controls, verified installation, environment configuration, workspace/application/key/connection/policy steps, and a link to comprehensive docs                               |
| /trust                                           | Accurate security/data handling, password-hash ownership versus Google authentication, credential storage, and limits of current readiness                                                                                       |
| /support                                         | Clear recovery/support paths; ticket creation through the actual authenticated flow; configured contact channels only; explain sign-in requirement without a dead end                                                            |
| /status                                          | Actual available health information, precise unavailable states, timestamps/source where present; no invented uptime history or “all systems operational”                                                                        |
| /changelog                                       | Real changes with dates and readable categories; no artificial release history                                                                                                                                                   |
| /legal/privacy and /legal/terms                  | Quiet reading layout, navigation, version/status, and honest legal approval state                                                                                                                                                |
| /signin and /signup                              | Premium, purposeful auth layout; password and configured Google entry; clear required/optional profile fields; all verification, resend, recovery and reset states; reliable return destination handling                         |
| /docs                                            | Useful developer hub with first-success path, task-based groups, search, and SDK/API entry points                                                                                                                                |
| /docs/[...slug]                                  | Semantic rendered docs, true heading anchors, reading layout, code controls, related/previous/next links, responsive navigation and accessible table of contents                                                                 |
| /docs/reference                                  | Native and compatibility API distinction, authentication, operations, payloads, errors, streaming, and accurate generated-reference source                                                                                       |
| /console                                         | A first-run path that leads to real workspace/application/provider/policy/key actions; clear current workspace and readiness; useful actual recent activity                                                                      |
| /console/applications                            | Explain application profiles; create/edit/bind with real forms and workspace context; no orphan links                                                                                                                            |
| /console/keys                                    | Scope, create/revoke, one-time reveal/copy/download where supported, clear secret handling, actual permission feedback                                                                                                           |
| /console/connections                             | BYOK/provider setup, supported credential modes, check/readiness status, encrypted storage explanation, safe failure states; never echo credentials                                                                              |
| /console/models                                  | Tenant-safe model list/comparison, declared versus measured evidence, unknown/stale/fixture states, prices/units, actual eligibility information                                                                                 |
| /console/policies                                | Useful editing and explanation of requirements/caps, validation, revisions and actually implemented comparison; retain advanced JSON where needed and do not fabricate rollback                                                  |
| /console/tools                                   | Explain selection versus execution; definitions/schema/catalog scope, import/export fidelity and partial success; preserve binding, authorization, and filters                                                                   |
| /console/routes                                  | Clear route preview, input/policy context, eligible/refused result, rationale, retained/selected model, tools, reproducible request; explain if preview invokes a classifier                                                     |
| /console/playground                              | Make an actual test understandable; visible funding/readiness, explicit submit, readable output, optional event inspector, cancellation, real terminal/error states, safe sample presets                                         |
| /console/requests                                | Useful filters, pagination and retained workspace/application context; actual request summaries and outcome/cost certainty                                                                                                       |
| /console/requests/[requestId]                    | Attempt timeline, selection versus actual provider model/fallback, policy/catalog revisions, tools, refusal/error and cost meaning, safe copyable diagnostics                                                                    |
| /console/usage                                   | Correct currency/unit formatting and actual filters; distinct estimated/reserved/confirmed/uncertain amounts; honest empty/error states                                                                                          |
| /console/billing                                 | Distinctly simulated billing, limits and demo checkout outcomes; no false real credits, payment processing or invoices                                                                                                           |
| /console/team                                    | Membership, roles, invitations and actual permission-dependent actions; temporary/no-delivery states explained accurately                                                                                                        |
| /console/support and /console/support/[ticketId] | Ticket creation/list/detail/replies/state, workspace context and visibility; no fake submission or hidden failures                                                                                                               |
| /console/settings                                | Actual profile, workspace settings, credential-management explanation, consent/retention values from real responses; unknown data must not become fabricated defaults                                                            |
| /admin                                           | Platform operations overview with only real available metrics and clearly unavailable projections; explain administrator scope                                                                                                   |
| /admin/registration                              | Open/invite-only controls and allowlist operations with clear consequences, pending/confirmed states, and audit context                                                                                                          |
| /admin/flags                                     | Platform/region/tenant/user targeting supported by actual contracts; clear precedence, preview and effective-state distinctions where available; preserve dangerous-action safeguards                                            |
| /admin/budget                                    | Actual platform admission/funding limits, currencies, reservations and constraints; display precise amounts and capability limits                                                                                                |
| /admin/support and /admin/support/[ticketId]     | Operator inbox, filtering/assignment/status/replies supported by the API; customer/operator visibility unmistakable                                                                                                              |
| Shared / system                                  | Header/footer, themes, mobile menus, breadcrumbs, dialogs/toasts, loading, empty, expired session, forbidden, unavailable, 404 and error recovery; status never conveyed only by color                                           |

Do not hide difficult pages from navigation or call an unchanged page redesigned because it inherited a new background color. Each entry needs an intentional layout, copy pass, appropriate states, and evidence.

## 8. Documentation: a developer product, not displayed Markdown

Inspect the current official OpenAI documentation as an information-architecture reference:

- [API documentation](https://developers.openai.com/api/docs)
- [Developer quickstart](https://developers.openai.com/api/docs/quickstart)
- [API reference](https://developers.openai.com/api/reference/overview)

Borrow the useful structural patterns: grouped navigation, an obvious first-success path, real task-oriented guides, a reading column, a heading-based table of contents, language-specific installation/examples, copy controls, and a distinct endpoint reference. Adapt them to Heimdall's actual scope. Do not copy brand visuals, prose, unsupported playground features, or an AI documentation assistant.

The current documentation article renders its Markdown body in a pre element and creates section links without rendered heading IDs. Replace that with a safe semantic rendering pipeline. Use one canonical heading/slug algorithm shared with the docs generator/index, including duplicate headings and non-ASCII cases. Render paragraphs, nested lists, tables, emphasis, links, inline code, fenced code with language, blockquotes, and approved callouts. Avoid executable MDX or arbitrary HTML unless there is a justified, constrained, tested authoring requirement. Do not use unsanitized HTML injection.

Ensure H1 appears once, anchors resolve, direct fragment URLs work, search links land on readable pages, and sticky navigation does not cover headings. The desktop reading layout should offer left topic navigation, a comfortable central article, and a restrained right outline where appropriate. Mobile needs usable drawers or collapsible navigation, accessible controls, no screen-wide horizontal overflow, and horizontally scrollable code/tables only where necessary.

Add code copy buttons with success/failure feedback, real language tabs where the examples differ, wrap/scroll controls where useful, and correct accessible semantics. Syntax colors must work in both themes. Previous/next and related-content links should help a developer proceed rather than duplicate every route in a giant grid. Preserve direct URLs or supply explicit tested redirects if a slug must change.

Audit all 11 currently public articles:

- getting-started
- concepts/routing
- concepts/policies
- concepts/activity-and-cost
- concepts/idempotency-and-streaming
- concepts/mock-billing
- guides/quickstart-python
- guides/quickstart-typescript
- guides/recipes
- guides/troubleshooting
- reference/errors

Keep internal/notes private: exclude it from rendering to public users, search, sitemap, feeds, generated public navigation, and machine-readable documentation indexes. The reviewed content directory has 12 files because it includes that private article; do not describe all 12 as public.

Provide or improve verified guides for these tasks, reusing existing articles when appropriate: create a workspace/application and key; connect a supported BYOK provider; configure a policy; run a first invocation; inspect route versus invocation results; understand model-profile provenance and evidence; use optional tool selection without executing tools; integrate DeepSeek Harness; integrate an ordinary chat/RAG backend; use the OpenAI-compatible endpoint within its limitations; handle streaming/cancellation/retries/idempotency; operate local/self-hosted Heimdall; troubleshoot auth/provider/catalog/classifier readiness. Write no “how-to” that requires an invented endpoint or method.

OpenCode/Codex integration can be documented only to the extent the checked connector/configuration supports it. Do not label an unverified provider substitution as full harness integration with prepared requests and tool filtering. Similarly, a chat application's server must hold the Heimdall key; examples must not put server/provider secrets in browser JavaScript.

Generated API reference output must be regenerated through its real source and tooling. Do not manually alter generated Markdown to conceal a schema mismatch. Clearly distinguish inference endpoints, console/account operations, and platform-administrator operations. Show relevant permission/auth/error requirements and verify the actual OpenAPI route before linking to it.

## 9. Known copy and frontend defects to verify and repair

Read the companion audit for source traces. Reproduce against the current checkout; some files may change before you begin. These are priorities, not permission to bypass contracts.

### Correct misleading product and security copy

- Trust/settings still describe passwords as exclusively identity-provider-owned. The implemented local password flow uses salted hashes. Explain actual ownership and configured identity methods without implying plaintext password storage or production email delivery.
- Product copy calls policy “a ceiling, never a floor,” despite minimum quality requirements. Describe requirements, quality floors, and caps accurately.
- Routing docs describe quality-first ranking with cost as a tie-break. Compare the current eligibility and ranking code: quality requirements are gates, then eligible candidates are compared using implemented expected-cost logic and retention rules.
- Remove internal FE task IDs from public catalog copy, stale generic “under construction” assertions, misleading unconfigured OAuth affordances, and blanket secret-storage claims. Distinguish a raw one-time API secret from its persisted digest and a provider key from its encrypted server storage.
- Do not imply policy rollback, complete catalog population, actual model certification, all providers, or lossless imports unless code and a targeted probe establish them.

### Correct SDK examples using actual implementations

The Python SDK lives under sdk/python/src/heimdall_sdk. Its SdkResult has ok/value. Its SdkError has direct code/message/retryable/certainty/status attributes; it does **not** expose an error member. Several public Python snippets currently use response.error.code. Correct every occurrence and test success and failure branches.

AsyncHeimdallClient currently does not implement an asynchronous context-manager protocol. Do not use “async with AsyncHeimdallClient(...)” unless separately authorized SDK work actually adds and verifies that protocol. Instantiate it and await its real methods. Both the Python class and create_client factory are real; do not incorrectly remove a valid factory because older records call it invented.

The TypeScript SDK exports HeimdallClient and createHeimdallClient. Its invoke return can be a response or stream. Narrow the actual union, handle ok/error, then read value; do not read status/candidateId directly from the wrapper. Tool data and returned continuity state belong to the correct contract: route results and invocation results are not interchangeable.

Recipe requests must match the canonical schema. Enabled tool selection requires a catalog. Use the actual routingState shape rather than the old invented priorState.continuity field. Use accepted outcome labels rather than “accepted.” Do not assume the final invocation event contains selectedToolIds when the contract does not promise it. Recheck stateVersion/objective and the full request requirements instead of copying an incomplete transcription.

Verify installation by executing local source/artifact rehearsals. The TypeScript package currently has a workspace dependency on @heimdall/contracts and is private; a generic npm install ./sdk/typescript claim is not established simply because the directory exists. Keep source/pack instructions true, handle required artifacts/dependencies, and do not change license/publication settings as a shortcut. Python installation should use the actual package/module names and supported version. Placeholder registry commands may be shown in clearly marked future-distribution sections, not the main working quickstart.

Turn snippet checks into meaningful execution/compile tests against deterministic fake HTTP responses or existing fixtures. Test error handling and request validation, not just whether a string contains “response.value.” Do not execute real paid providers to prove docs syntax.

### Repair frontend flow gaps that affect usability

- Make first-workspace onboarding actionable using the existing workspace endpoint and correct session/CSRF handling. An empty state with no way to create the prerequisite is not acceptable.
- Preserve the selected workspace and applicable application/status/filter context through navigation, request detail links, and pagination. Verify two workspaces and permissions; do not fix context loss by weakening tenant boundaries.
- Distinguish failed API reads from valid empty lists. Remove fabricated retention/settings defaults shown after a failed fetch. Label unavailable data and provide real recovery actions.
- Verify tool import/export fields, including inputSchema, bundle, and binding semantics. Report partial per-entry imports honestly. Preserve fields supported by the existing contracts; do not silently drop them or imply transactionality that does not exist.
- Check policy comparison actually renders; a defined but unused helper is not a working comparison. Do not invent rollback/rebind controls without an endpoint and authorization behavior.
- Check authentication text in each phase; validate safe same-site return destinations; preserve useful requested destinations through password and Google flows where supported. Reject external/protocol-relative return URLs. Handle resend failures, cooldown and recovery without account enumeration or revealing OTPs.
- Fix theme state so the saved/system choice, first render, toggle label, brand variant, and graphics agree. Handle storage errors and hydration. A picture using only system preference must not contradict an explicitly selected theme.
- Treat refused/error/cancelled/truncated/interrupted streams as their actual terminal states, not “Stream finished” success. Allow cancellation while connecting and streaming where supported. Keep uncertainty/cost consequences understandable. Render useful model output and an optional technical event inspector rather than presenting raw JSON as the only answer.
- Make copied request/export examples safe with arbitrary user text, including quotes and newlines. Use correct serializers and shell quoting for the named shell. Never interpolate an untrusted prompt into an executable command unsafely, and never include a displayed provider secret.
- Verify money units against the canonical contract before formatting. Preserve exactness and currency; a field called “Minor” is not sufficient proof that dividing by 100 is correct. Do not combine uncertain amounts into confirmed totals or double-count reservations and settlement.

If a discovered defect requires substantial gateway behavior changes, reproduce it, record the affected endpoint/module and risk, and separate it from the visual work. A thin frontend integration correction using an already approved endpoint is within scope. A new funding model, provider integration, identity policy, model-certification rule, or database domain feature is not implied by permission to redesign.

## 10. Bottom-up execution plan

Create docs/frontend/redesign-execution-plan.md as the task-status ledger, with the cards below expanded into executable checklists. Track TODO, READY, IN_PROGRESS, BLOCKED and DONE. Every card needs dependencies, owner, touched paths, output, acceptance criteria, and actual verification evidence. “DONE” means its criteria pass; “BLOCKED” must name the exact dependency and the independent work still possible.

Update brain.md after meaningful completion or decision change with what changed, why, tests actually run, limits, and the next ready tasks. Keep historical records intact. Update the existing frontend plan only where the new work changes a real acceptance/status record; do not claim the old release/live cards complete because a redesign passed.

Execute in dependency order. Several ready blocks can be built in a batch, and work in independent paths can proceed concurrently if your tooling/instructions authorize it. Do not run multiple agents editing the same token/shell file. Do not interpret the list as “one card per user message.” Continue until every unblocked card is complete.

| Card  | Block                                                                                                  | Depends on                 | Completion evidence                                                                                        |
| ----- | ------------------------------------------------------------------------------------------------------ | -------------------------- | ---------------------------------------------------------------------------------------------------------- |
| RD001 | Baseline inventory, source review, route/state/claims map, current checks and screenshots              | None                       | Complete source/route inventory; dirty work preserved; baseline defects separated from new regressions     |
| RD002 | Impeccable context and replacement concept; product/surface briefs and source-of-truth decision record | RD001                      | Approved founder direction encoded; mode and coherent concept fixed; no contradictory green identity       |
| RD003 | Copy terminology and claims register; verified capability/readiness vocabulary                         | RD001                      | Claims tied to current evidence; password, costs, tools, catalog and billing distinctions correct          |
| RD004 | Safe documentation AST/rendering and heading/index agreement                                           | RD001                      | Semantic rendering, anchor/search links, duplicate headings and private exclusion tested                   |
| RD005 | Token/type/font/theme foundation                                                                       | RD002                      | Light/dark tokens and licensing; actual theme/SSR behavior verified; master/delivered sources synchronized |
| RD006 | New brand/graphic/icon/social asset family                                                             | RD002, RD005               | All source/export references and manifests correct; visible assets inspected; no stale green active assets |
| RD007 | Accessible shared controls, feedback, forms, tables, navigation and overlays                           | RD005                      | Complete keyboard/touch/focus/error/loading/disabled states; reusable public/operational variants          |
| RD008 | Responsive public, auth, docs, console and admin shells                                                | RD006, RD007               | Clear distinct surface modes; safe menus/landmarks/context; mobile and dark variants                       |
| RD009 | Executable Python/TS/install/API examples and source-based packaging guidance                          | RD003                      | Fake-transport execution/strict compile; canonical request validation; no invented API or registry release |
| RD010 | Public sculptural routing scene and scroll narrative                                                   | RD005, RD006, RD007        | Lazy public-only loading; truthful illustrative data; still/reduced-motion/WebGL-loss fallbacks            |
| RD011 | Landing and product pages, full persuasion copy                                                        | RD003, RD008, RD009, RD010 | Benefits/mechanism/action understood; routes/calls to action real; public desktop/mobile evidence          |
| RD012 | Public models, trust, self-host and setup                                                              | RD003, RD008, RD009        | Accurate catalog/security/readiness/setup claims and meaningful next actions                               |
| RD013 | Public support, status, changelog and legal reading surfaces                                           | RD003, RD008               | Correct channels/status; honest legal draft/approval state; usable recovery/help paths                     |
| RD014 | Documentation hub, navigation, search, article templates and reference                                 | RD004, RD008, RD009        | All existing public pages rendered; responsive search/TOC/copy/links; generated outputs current            |
| RD015 | Rewrite concepts, quickstarts, recipes, errors, integration and troubleshooting docs                   | RD003, RD009, RD014        | Complete public article coverage; runnable examples and truthful current versus planned behavior           |
| RD016 | Authentication and account-phase experience                                                            | RD003, RD008               | Signup/signin/verify/resend/recover/reset/configured OAuth; safe destinations and real errors tested       |
| RD017 | Onboarding, applications, keys and provider connections                                                | RD008, RD016               | First-workspace path and actual supported mutations; secrets safe; workspace context retained              |
| RD018 | Models, policies and tool management                                                                   | RD003, RD007, RD008, RD017 | Evidence states, editor/comparison, scoped import/export and partial results verified                      |
| RD019 | Route preview and playground/streaming experience                                                      | RD007, RD008, RD017, RD018 | Correct request/result shape; explicit execution, terminal states, cancellation and safe exports           |
| RD020 | Request activity/detail, usage and simulated billing                                                   | RD003, RD008, RD017        | Preserved pagination/filters; attempt certainty; exact money; demo funding unmistakable                    |
| RD021 | Team, settings and customer support                                                                    | RD003, RD008, RD017        | Accurate auth/settings; roles/invitations and actual support lifecycle; failed reads not invented defaults |
| RD022 | Admin overview, registration, flags, budget and support                                                | RD003, RD008, RD020, RD021 | Permission gates, targets/precedence and real operations preserved; no fabricated platform metrics         |
| RD023 | System states, transactional text, metadata, sitemap and asset/reference cleanup                       | RD011–RD022                | Complete error/empty/permission/loading/recovery coverage and public/private indexing checks               |
| RD024 | Batched visual/accessibility/functional/performance review and correction                              | RD023                      | Route/state matrix evidence, relevant suites/build/bundle checks, scoped defects corrected                 |
| RD025 | Finish handoff, design documentation, final evidence and honest unresolved list                        | RD024                      | Impeccable finish requirements met; ledgers/brain synchronized; no false release or live claims            |

RD004 and RD003 are useful independent work while the visual concept is being resolved; RD009 can proceed before the complete site exists. Build reusable foundations before pages. Verify endpoint/contracts at the time of each page integration rather than leaving all wiring to a final big-bang task.

For a genuine external blocker, finish all other blocks, make the completed result reviewable, and report what remains. Do not substitute disabled dummy buttons, fabricated mock “success,” empty handlers, TODO implementations, or permissive auth for an inaccessible integration.

## 11. Verification and completion standard

Record a route/state matrix with source path, mode, copy reviewed, layout updated, light/dark, desktop/mobile, loading/empty/error/permission/success coverage, functional checks and remaining limits. Use clearly labeled local fixtures when authenticated data is unavailable; fixtures are not proof of a live auth/provider/database workflow. Do not ship a temporary public fixture or bypass administrator guards for screenshots.

Verify meaningful responsive widths around 320/390, 768, 1280 and 1440 pixels. Include 200% zoom, keyboard-only use, focus visibility/order, screen-reader semantics, form labels/errors, reduced motion, light/dark/system preferences, and touch operation. Avoid page-level horizontal overflow; deliberate code/table scrolling must be contained and discoverable. Check dialogs restore focus and menus announce state. Accessible contrast and status labels are mandatory.

Functional regression coverage must include workspace creation/context, application/key/connection actions, policies/tools, authenticated/support/admin permissions, filter pagination, safe auth return URLs, malformed/expired OTP/error/cooldown states, copy actions, theme persistence, docs anchors/search/private content, and streaming refusal/error/cancel/truncation states. Run database-backed flows only when local dependencies are available; record skipped coverage precisely. Never count a mocked HTTP response as a successful real provider call.

For SDK documentation, validate representative payloads against the canonical schemas and run both success/error examples against deterministic transports. Compile TypeScript snippets with the actual exports and types. Run Python examples against the actual package. If a command is future-only, label it and keep it out of the executable quickstart.

Use the installed package scripts. Current relevant commands, from the repository root, are:

    pnpm boundaries
    pnpm typecheck
    pnpm --filter @heimdall/ui test
    pnpm --filter @heimdall/ui typecheck
    pnpm --filter @heimdall/web test
    pnpm --filter @heimdall/web typecheck
    pnpm --filter @heimdall/web build
    pnpm --filter @heimdall/docs build
    pnpm --filter @heimdall/docs generate
    pnpm docs:check
    pnpm bundle:budget

Verify those scripts still exist before using them. Use the repository's toolchain requirements and local startup guide; do not reinstall everything reflexively or change lockfile/tool versions without need. Format touched files with the installed formatter. Root lint covers a broad dirty tree: report baseline failures separately instead of mass-formatting unrelated work. Run contract generation checks and focused gateway tests if you change a supported seam; broaden testing only where the diff and failures justify it.

Update tests that deliberately lock the superseded green identity, old typography, or invalid snippet assumptions. Retain checks that protect secrets, provenance, authorization, workspace isolation, accessibility and asset integrity. Do not delete a failing test merely to get green status; replace outdated assumptions with tests for the accepted behavior. Avoid hundreds of brittle style snapshots that mirror the implementation.

Measure before/after public and operational bundle sizes. Keep existing bundle budgets; do not raise them merely to accommodate an inefficient scene. Check page responsiveness and loading with the graphics enabled and fallback modes. Record Lighthouse or similar measurements only if actually run, with environment/context; no invented scores or “WCAG certified” claims.

Retain CSP, server-only secret boundaries, CSRF/session behavior, OAuth constraints, and tenant/operator guards. Sanitized Markdown rendering, safe links/return URLs, secret-free exports, and private docs exclusion are required. Do not make every component a client component: keep static/read content and server data work on the server, with small interactive islands.

No paid model/classifier/evaluation calls are needed for this assignment. The founder's aggregate live-test cap remains USD 2, and separate authorization/budget enforcement is required before any paid run. Do not activate production email, use a real support contact, deploy, or publish as part of visual QA.

## 12. Final deliverables and report

Deliver the complete redesigned frontend and rewritten public/operational/documentation copy, not a design-only mockup. Include:

- Replacement design-system documentation, product/surface briefs as required by Impeccable, updated brand guide, claims register, original/licensed assets and synchronized manifests/tokens.
- A dependency-based execution ledger with each card's truthful status and verification evidence, plus brain.md decision/progress checkpoints.
- Real safe rendered documentation with tested navigation/anchors/search, verified SDK/install/API examples, and accurate integration guides.
- Corrected frontend defects identified in this brief where they can be fixed using approved existing contracts.
- Batched representative desktop/mobile and light/dark evidence covering public, docs, auth, console and admin; include a reviewable route/state coverage record.
- A concise final report linking the changed files and evidence, listing what is complete, tests actually run, original versus introduced failures, and genuine remaining external/backend/legal gates.

Success means the site looks like a deliberate premium product, explains why and how to use Heimdall, has documentation developers can follow, and preserves working behavior. The founder must be able to open it and test it. Passing this redesign is not deployment approval, legal approval, registry publication, real-catalog activation, completion of a database-skipped auth lifecycle, or closure of the backend live release gates.

Begin now with RD001 and Impeccable setup, then continue through all executable cards to a complete reviewable result. Do not wait for another nudge after each task.
