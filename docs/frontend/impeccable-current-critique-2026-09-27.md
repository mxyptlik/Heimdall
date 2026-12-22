# Heimdall — independent design assessment A

Method: independent design subagent `/root/impeccable_critique_a`; source and live-browser review, before detector or assessment B findings. Date: 2026-09-27. Stable target: `apps/web/src`.

## Design specificity verdict

The optical-bench identity feels authored for Heimdall. The single orange trajectory, violet apertures, warm stone sculpture and expressive serif promise make filtering and selection tangible. Preserve this approved family. The homepage is considerably more specific than a generic developer landing page.

That specificity currently reaches composition more strongly than interaction. Secondary public pages mostly become a large heading followed by ruled prose, while operational pages repeat broad inline forms and tables. The strongest next step is to make constraints, readiness and routing decisions visibly understandable in those surfaces. Adding more sculpture or boxes to the console would weaken the three-mode system.

The reviewed sources are the current implementation, rather than the outdated condition described in the master prompt: docs now render semantic Markdown; headings have real anchors; public copy distinguishes selection from tool execution; and native scroll animation actually runs. These improvements should be retained. The assessment does not equate an attractive local fixture with live product readiness.

## Design health score

All ten heuristics apply to the whole product because this scope includes documentation, account flows and operational tools. Public persuasion by itself would permit 7 and 10 to be n/a; they are not excluded from this product-wide total.

| #         | Heuristic                           | Score / 4 | Evidence and implication                                                                                                                                                                                                      |
| --------- | ----------------------------------- | --------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1         | Visibility of system status         | 3         | Textual pending, catalog, readiness and terminal states are useful. A failed console read replaces known workspace context with “No workspace yet.”                                                                           |
| 2         | Match between system and real world | 2         | The routing story is understandable, but raw identifiers, JSON rules and unlabeled minor-unit amounts require translation.                                                                                                    |
| 3         | User control and freedom            | 3         | Native navigation and disclosures, auth back controls and a real stream abort exist. The aggregated invocation form has no cancellation control; failed/denied states offer weaker exits.                                     |
| 4         | Consistency and standards           | 3         | Palette, type roles, rules and themes form a coherent family. The two playground forms have different profile defaults and input state; public navigation does not indicate the current page.                                 |
| 5         | Error prevention                    | 2         | Required fields, immutable policy preconditions and typed deletion confirmation help. Readiness is absent from the playground, destructive row actions use ordinary immediate submit buttons, and money units can be misread. |
| 6         | Recognition rather than recall      | 2         | Labeled navigation and docs help, but application IDs, policy references, tool application scope and assignee account IDs require remembering or finding values elsewhere.                                                    |
| 7         | Flexibility and efficiency          | 2         | Keyboard-capable native controls, tabs, search, filters and comparison are useful. Repeated credential/policy entry and separate invocation forms add friction; there is little acceleration for routine operators.           |
| 8         | Aesthetic and minimalist design     | 3         | Spacious public composition and quiet reading/operating typography work. Auth adds substantial introductory height and four optional fields before the primary email action.                                                  |
| 9         | Error recognition and recovery      | 2         | Clear interruption and uncertain-cost explanations prevent false success. Resource errors lose context; operator denial returns to ordinary sign-in; streaming HTTP failures lose the typed recovery explanation.             |
| 10        | Help and documentation              | 3         | Searchable semantic docs, working outlines and source-install guidance are substantial strengths. First-request setup still names prerequisites without enough contextual guidance from the actual forms.                     |
| **Total** |                                     | **25/40** | **Acceptable — significant task-flow work remains**                                                                                                                                                                           |

Scores reflect reviewed design and source behavior, not a certification or an executed live account/provider lifecycle. No P0 was established in this read-only assessment.

## Surface modes, hierarchy and information architecture

**Persuade:** The hero communicates an eligible-model gateway quickly and the visual metaphor is recognizable. Three workload paths and paired building/docs actions make sense. The public product page has a generous reading rhythm but puts its first actionable “Next” link after six sections. Models, trust, status, changelog and legal pages are truthful about their available evidence; their empty/unpublished state should remain honest. Product and self-host would benefit from small, exact routing/deployment diagrams and task-local next actions rather than additional general disclaimers.

**Read:** Docs have a proper reading column, topic navigation, an outline, heading permalinks, copy controls and previous/next links. All twelve current public articles were inspected, including the added model-profile article. At 1280px the Python article keeps its outline in a distinct right rail. At 390px the public header, browse disclosure, persistent search, description, metadata and inline outline occupy nearly the entire first viewport before the article body begins. The hub repeats the same topic taxonomy already visible in the sidebar. This is usable but spends attention on navigation before the developer's answer.

**Operate:** Workspace and platform scope are visually distinct, and task text uses the quieter sans-serif voice. Tables carry captions and textual state. The console's fifteen peer destinations create a long, partly scrollable rail. Create/edit/transfer tools often receive equal prominence instead of a list-first view with one clear task action. The greatest operational weakness is the memory bridge from setup resources into preview and execution, rather than the neutral visual treatment itself.

**Account phases:** The auth composition carries the optical identity effectively on desktop. Existing verify/recovery transitions move focus to the new heading and retain a clear back action. On mobile the story precedes the form, and signup's seven fields push the email create action several screens down. Verification/reset success, resend cooldown/error and expired-code behavior were inspected in source only; no credentials or codes were entered.

## What is working

1. **A meaningful visual world.** `home-hero.tsx` and its module CSS translate the approved panoramic bench into live HTML headings and controls. The illustration is marked decorative and “Illustrative routing” is visible. The mechanism belongs to the product rather than to a generic SaaS template.
2. **A credible reading system.** `markdown-content.tsx`, `docs-shell.tsx`, `docs-search.tsx` and the article template produce paragraphs, lists, tables, scoped headings and real anchor destinations. All inspected article outlines resolved; no page-wide horizontal overflow appeared at 390px or 1280px. Deliberate code/table scrolling remains local.
3. **Truthful states and a coherent family.** Catalog fixtures, unknown evidence, demo billing and incomplete output have explicit language. Themes persisted across public, docs, auth, console and admin in the observed browser. The console retains compact operational headings instead of copying the public theatrical typography.

## Priority issues

### [P1] A failed resource read tells users their workspace disappeared

**What:** With the isolated fixture in `error` mode, `/console/applications?workspace=ws-visual` renders a 503 message alongside “No workspace yet,” “Create a workspace,” an empty account label and navigation without the workspace query. The session still contains its existing workspace. `loadConsolePage` drops the session-derived context when a resource fails, and individual error branches construct an empty shell. Operator permission denial also returns an already signed-in user to ordinary sign-in without explaining lack of platform authority.

**Why:** An outage becomes a false onboarding state. Users can reasonably think their data was lost or repeatedly sign in to resolve a permission they do not have.

**Fix:** Return known shell context together with the resource error. Preserve workspace selection and links, distinguish unavailable data from no workspace, and provide a specific retry plus workspace/support exit. Distinguish operator 401, 403 and service-unavailable outcomes while preserving server guards. A forbidden page should explain the permission and link back to the customer console; it must not grant access.

**Evidence:** `apps/web/src/lib/console-page.ts:54`, `apps/web/src/app/console/applications/page.tsx:46`, `apps/web/src/components/console-shell.tsx:54`, `apps/web/src/lib/operator-session.ts:46`. Browser evidence: `console-applications-error-desktop.png`, `console-applications-error.ax.txt`, `admin-denied.ax.txt` in the A evidence directory. Suggested commands: `$impeccable harden`, `$impeccable clarify`.

### [P1] First execution asks users to reconstruct configuration, then presents two separate execution forms

**What:** `/console/playground` renders both “Invoke” and “Stream a response,” each with its own key, profile, policy and prompt. The first defaults to chat; the second defaults to coding-agent. Neither receives current readiness or selected application/policy context. `/console/routes` also asks for a free-text policy reference. Publishing a first policy starts with a raw JSON textarea, while the first-request guide gives prerequisite names rather than field-level scaffolding.

**Why:** A novice must learn the domain, find the actual values and decide between transport mechanisms before seeing a result. An expert repeats inputs and can run a different profile after switching forms. A general “Live mode” paragraph is not a readiness decision.

**Fix:** Use one request composer with an explicit output-mode control and shared non-secret field state. Show current workspace/application/policy context and actual readiness beside the execution action. Offer current policy choices, explain how to find the reference, link directly to missing prerequisites, and use valid deterministic sample requests. Keep the key write-only and temporary. Add structured policy guidance or validated presets while retaining advanced JSON; do not fabricate a new binding or readiness API.

**Evidence:** `apps/web/src/app/console/playground/page.tsx:60`, `apps/web/src/components/playground-form.tsx:13`, `apps/web/src/components/playground-stream.tsx:24`, `apps/web/src/components/route-preview-form.tsx:60`, `apps/web/src/app/console/policies/page.tsx:233`, `content/docs/getting-started.md`. Visual evidence: `console-playground-desktop.png`, `console-playground-mobile.png`, `console-policies-desktop.png`; rendered form inventory is in `route-register.json`. Suggested commands: `$impeccable onboard`, `$impeccable shape`, `$impeccable clarify`.

### [P1] Currency labels hide the distinction between an amount and an API minor-unit value

**What:** The fixture's payment `amountMinor: '100'` appears on `/console/billing` as “100 USD” under “Amount.” Usage and admin pages explicitly label minor units, but request-detail confirmed/estimated branches concatenate their `*CostMinor` strings directly with the currency. The current request fixture is uncertain, so those two detail branches were source-reviewed rather than rendered.

**Why:** The same number vocabulary changes between screens. A demo label correctly says no charge, but does not explain whether the amount is dollars, cents or arbitrary sandbox units. Real request-detail branches can imply a monetary amount 100 times the intended USD minor-unit value.

**Fix:** Establish one exact decimal/unit presentation contract. Either display “100 USD minor units” everywhere or render the correctly converted major-unit amount while retaining exact fractional precision and an accessible/raw-unit explanation. Label demo units explicitly. Keep estimated/reserved/confirmed/uncertain separate and preserve unknown values. Avoid floating-point arithmetic and do not change ledger units as a styling fix.

**Evidence:** `apps/web/src/app/console/billing/page.tsx:114`, `apps/web/src/app/console/requests/[requestId]/page.tsx:86`, `apps/web/src/app/console/usage/page.tsx:135`, `apps/web/src/app/admin/budget/page.tsx:64`. The billing desktop/mobile AX records contain the rendered “100 USD” cell; no dedicated billing PNG was captured. This is a source-and-rendered-text finding, not a claim that confirmed money was transacted. Suggested command: `$impeccable clarify`.

### [P2] Signup makes the user pay a large attention cost before creating an account

**What:** `/signup` places full name/email/password, then company, role, intended use and short bio before “Create account.” At 390px the public header and story precede the form; the first screenshot ends around the first field. The story is a large visual introduction even in verify/recovery mode.

**Why:** Four optional decisions are presented as part of the critical path, despite the actual account task requiring only three fields. A mobile visitor arriving from “Start building” must scroll substantially to finish and read deployment verification limitations afterward.

**Fix:** Put the task heading and required fields first on mobile. Move optional profile details under a clearly labeled disclosure or to the existing profile settings screen. Keep the delivery/access limitation near the primary action, preserve return destinations, and use a smaller reassurance treatment during verify/recovery. Preserve the approved sculpture and story on desktop without allowing them to dominate the account task.

**Evidence:** `apps/web/src/components/auth-forms.tsx:142`, `:181`, `:203`, `apps/web/src/components/auth-shell.tsx:8`, `apps/web/src/app/globals.css:1544`. Visual evidence: `signup-desktop.png`, `signup-mobile.png`, `auth-verify-mobile.png`, `auth-recovery-mobile.png`. Suggested commands: `$impeccable distill`, `$impeccable adapt`, `$impeccable onboard`.

### [P2] Motion runs, but the narrative does not yet demonstrate the full routing cause and effect

**What:** Native desktop motion is observable. The plate changes from identity transform at scroll 0 to scale 0.97 / translateY −25.36px by scroll 720. The conceptual route's dash offset changes from 380px at 0/720 to 275.862px at 1440 and 0px at 2160. The circle branches and selected middle node remain the same while a horizontal line is progressively drawn. Optional authorized-tool selection and the returned decision context are explained in prose but are not distinct visual stages. `/product` has no comparable mechanism visual.

**Why:** The current motion provides spatial polish and a route trace. It does not yet teach the master prompt's full sequence of request → constraint filtering → eligible selection → optional tools → response/decision. A founder can reasonably see the immersive requirement as only partially met even though animation is technically present.

**Fix:** Preserve the bench and native scrolling. Add deterministic, labeled stage changes that show rejected candidates, the eligible selection, optional tool visibility and the response/decision handoff. Synchronize active prose with visible state and give mobile/reduced-motion users the same understandable still or stepwise sequence. A richer SVG/CSS sequence can satisfy this; WebGL is optional and should follow a measured need rather than becoming a mandatory dependency.

**Evidence:** `apps/web/src/components/home-sections.tsx:28`, `apps/web/src/app/globals.css:1395`, `apps/web/src/components/home-hero.module.css` native bench keyframes, `apps/web/src/app/product/page.tsx`. Visual evidence: `home-desktop.png`, `home-scroll-1.png`, `home-scroll-2.png`, `home-scroll-3.png`, `home-mobile.png`; measured styles in `motion.json`. Suggested command: `$impeccable animate`.

## Cognitive load

| Checklist item         | Finding                                                                                                                                                                                                                               |
| ---------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Single focus           | Public hero and docs article pass. Playground splits one test into two equally available forms; settings mixes seven task sections.                                                                                                   |
| Chunking               | Fail in the console's fifteen sibling destinations, docs' six concept siblings and signup's four optional profile decisions following the three required fields.                                                                      |
| Grouping               | Visual rules and headings help. Console navigation lacks task-family grouping, and duplicated playground inputs form two competing groups.                                                                                            |
| Visual hierarchy       | Strong public promise and reading headings. Onboarding and execution need a stronger next-action hierarchy than repeated explanatory notices and form headings.                                                                       |
| One thing at a time    | Fail for the first invocation: prerequisite discovery, credential entry, policy recall, profile choice and output mode are simultaneous concerns.                                                                                     |
| Minimal choices        | Fail at the fifteen-link console rail, six-link concept group, nine-result “policy” search, five operator inbox filters and five ticket states. Native select options are disclosed on demand; they are not all continuously visible. |
| Working memory         | Fail for policy references, application IDs, tool scope and assignee IDs. Request export and persistent workspace text are helpful recognition aids.                                                                                  |
| Progressive disclosure | FAQ, event inspector, export snippets and mobile navigation pass. Optional signup details, advanced JSON and operational create/edit forms need similar restraint.                                                                    |

The first-request operational path fails at least four items and has high cognitive load. Reading has moderate load: the content is useful, but the shell spends considerable space on search/outline before the answer. Public hero decisions have low load. The report does not treat every list of more than four as inherently defective; it identifies points where the user must choose among peers.

## Emotional journey

The public opening is the emotional peak: warm, tangible and confidently composed. Documentation keeps that trust by explaining real boundaries rather than inventing performance. The valley arrives between “Start building” and first execution: a long signup form, development-only verification delivery, several setup prerequisites and free-text references. The existing verification heading focus/back controls and textual incomplete-output explanations provide useful reassurance.

The end of the first-run journey needs a stronger next step. Overview explains that no real request has been recorded, but the operator-dependent prerequisite path and raw composer do not create a clear sense of progress. A denied operator user sees sign-in again, which suggests account failure rather than a known permission boundary. Preserve honest readiness; explain ownership and the next available action instead of pretending success.

## Persona red flags

**Jordan — first-time application developer:** From the hero, Jordan reaches a seven-field signup and then prerequisites named workspace, application, provider, policy and key. The first policy textarea does not explain an accepted rule at the point of creation, and preview asks for the policy reference without a chooser. The first-request guide is a useful overview but does not bridge these exact form decisions. Jordan is likely to stop before a first preview.

**Alex — experienced operator:** Alex can use filters and model/policy comparison, but needs to choose between two invocation forms and re-enter key/policy/prompt. Switching from aggregate to streaming changes the default workload profile. Activity filtering and ticket assignment rely on raw IDs. The fifteen-link rail is recognizable but slower to scan than grouped configuration, testing, monitoring and workspace sections.

**Casey — distracted mobile builder:** At 390px the auth story precedes the form and signup's optional profile fields precede the submit action. The docs article has significant navigation/search/description/outline height before its body. The app reflows without page-wide horizontal overflow, but local wide tables rely on the user discovering sideways scrolling. Secret preservation should remain intentionally limited; non-secret request/form continuity can be improved without persisting credentials.

Screen-reader output, actual 200% zoom and touch hardware were not exercised; do not infer their success from these personas. Source contains useful labels, captioned tables, focus styles, auth heading focus and shared keyboard tab behavior.

## Minor observations

- The public header has no current-page indicator. Docs and console have one. A small active state would improve orientation without adding decoration.
- `CodeBlock` presents plain monospaced code without syntax tokens, wrap control or line emphasis. It has copy/failure feedback, so this is a reading-craft opportunity rather than the old raw-Markdown defect.
- Recipes' frontmatter title is “Recipes” while its first Markdown heading is “Integration recipes”; the template keeps both, yielding one H1 and an unnecessary near-duplicate H2/outline entry.
- Documentation sequence follows global content order, so “Next” can leave a task path for an unrelated concept. Task-specific related links would help more than a larger index.
- Operator reply defaults to public with a generic “Post” submit action. The select states visibility clearly, but a composer-wide mode treatment and “Send public reply” / “Save internal note” action would make the high-stakes distinction harder to miss.
- Plain console buttons do not consistently use the shared danger/secondary variants: revoke/remove/archive and ordinary actions look alike. Source has appropriate shared variants; apply them deliberately instead of only inheriting broad button CSS.
- The public animation exclusions preserve usable static mobile content. Reduced-motion and unsupported-browser behavior were source-reviewed; preference emulation is not supported by the available browser API and was not claimed as executed.
- Empty ticket history currently renders an empty list beneath “History.” A compact “No history yet” message would distinguish absence from a failed read.

## Independent technical corroboration

1. **P2 — Collapsed console and platform menus collide with the wordmark at 320px.** Screenshots show “HeimdallWorkspace menu” and the platform equivalent occupying the same visual space. `console.css:365–374` uses `minmax(0, 1fr) auto`, allowing the brand column to shrink below its nonshrinking SVG/text contents. Opening the menu moves it into a full row and removes the collision. Preserve that safe wrapping behavior for the collapsed state too. This fails RD008's narrow-shell clarity; it affects every protected page in this width class.
2. **P2 — API-key application selection creates page-level horizontal overflow at 320px.** On `/console/keys`, `document.documentElement.scrollWidth` was **342px** against a **320px** viewport. The application `<select>` at `keys/page.tsx:115` has intrinsic width 321.6px and a right edge of 341.6px. It is a direct child of the inline form, outside the `.heimdall-field` control rules. Bound and style the selector consistently with other controls; do not hide the overflow. The keys table's separate scrolling is intentional and is not the cause.
3. **P2 — Hero hover color breaks dark-theme text contrast.** Active `home-hero.module.css:256–257` uses one literal hover orange while dark text remains `#281b12`, producing 3.20:1. Use a theme-aware hover state that preserves the action's accessible foreground/background pairing. The detector catches the undocumented literal; source/runtime evidence explains its user impact.
4. **P2 — Platform denial is presented as another sign-in request.** The denied fixture supplies a valid customer session but refuses the operator probe. `/admin` redirected to `/signin?returnTo=/admin`, with no permission explanation. `operator-session.ts:42` collapses every non-OK authority probe into null and `:55` redirects all nulls. Distinguish unauthenticated, forbidden, and unavailable states using the existing response status; preserve the server authorization guard. This violates the master's permission/recovery presentation requirement and can send a signed-in ordinary member through a repeated login loop. The screenshot is evidence of presentation under a synthetic 403, not real authorization verification.
5. **P2, source-supported — Request-detail return links discard context.** `console/requests/[requestId]/page.tsx:160` returns to `/console/requests` without workspace or list filters. The one-workspace visual fixture cannot prove a cross-workspace failure, but the link construction clearly does not preserve the accepted context contract. Correct the frontend navigation and verify two workspaces plus filters independently.

Additional evidence-backed opportunities:

- The homepage is a genuine raster sculpture with two native scroll effects, not a live 3D scene: there are zero canvas elements. At scroll 720px the plate reached `translateY(-25.36px) scale(0.97)`; at 1440px the routing trace dash offset changed from 380px to 275.862px. The narrative is real, but it only moves the whole plate slightly and draws one branch while four stages remain prose. The master's request/candidate/tool/response cause-and-effect ambition could be stronger with a deterministic stage-driven explanation, preserving the still scene and avoiding provider calls. The product page currently contains text sections only, with no corresponding optical narrative.
- The playground truthfully warns about live charges and requires explicit submission. Its two similar invoke/stream forms ask users for keys and policy references independently, with no visible first-success readiness path in the captured viewport. Bring the configured application/readiness context and explicit execution mode into one coherent task flow without inventing server features.
- Desktop workspace navigation exposes 15 equally weighted destinations. Mobile disclosure contains the same list in two columns. Task groups and an explicit current destination in the collapsed summary would reduce the recognition burden while preserving every destination.
- Viewer keys still render an enabled “Create key” form. No form was submitted. The server remains the authority; the presentation should explain the viewer's allowed actions instead of offering a known role-inappropriate path and waiting for failure.
- `packages/ui/src/forms.tsx` destructures `required` in `Input`, `Textarea`, and `Select`, then only forwards `aria-required`; native HTML `required` is omitted. Current reviewed page forms generally use their own native required controls, so this is a shared-primitive source defect, not an observed failure of those page forms. Preserve native constraint semantics when these primitives are consumed and verify meaningfully.

Both passes covered 38 current page sources and 50 route URLs using the existing synthetic fixture. A finished before B findings entered the parent context. B performed exactly one detector invocation with 45 advisories (32 font-size, 11 color, 2 radius); no ignore entries existed. The current critique concerns local frontend behavior, not live release readiness. Existing approved scope and master-prompt decisions authorize the repair batch. No new material design decision is needed.
