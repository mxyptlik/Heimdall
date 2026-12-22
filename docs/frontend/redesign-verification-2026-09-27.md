# Redesign verification and direction record

Date: 2026-09-27. Current status: local implementation, bounded verification, independent finish handoffs and design documentation completed. Source authority: founder-approved master prompt and explicit implementation instruction. The approved optical-panorama composition supersedes the chronological mockup-stage notes below. Ship covers the independent review's five scored fixes; live and manual/device gates remain open.

## Current evidence

The shared system and all public, documentation, auth, console and admin surfaces were rebuilt. Native local fonts, optical brand assets, generated alpha sculpture, semantic documentation, copy/export controls, keyboard dialogs/tabs, mobile navigation, request exports, terminal handling and truthful cost/permission/readiness states are implemented. See the finish-review input for the artifact and evidence inventory and [the 38-source coverage matrix](redesign-surface-matrix-2026-09-27.md) for per-route evidence and unverified variants. Docs generation checks 13 records: 12 public articles and one internal/private record; the latter is excluded from public routes/indexes.

| Check                                 | Current result                                                    | Practical scope                                                                                    |
| ------------------------------------- | ----------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Web tests                             | 20 files / 110 tests passed                                       | First finish-review fix batch included; controlled DOM/transports, no live paid/auth journey       |
| Web typecheck / Next production build | Passed, 51 routes                                                 | Final curl test environment correction included                                                    |
| Root TypeScript / boundaries          | Passed, 234 source files; 17 boundary self-test cases             | Architecture/type checks                                                                           |
| Full repository suite                 | Earlier consolidated run: 663 passed / 212 skipped                | Skips remain unverified; not live release evidence                                                 |
| Docs and console schema checks        | Current, 13 generated records (12 public, 1 private)              | Public content excludes private material                                                           |
| Python public examples                | 3 passed in earlier run                                           | Real SDK with controlled local HTTP transport                                                      |
| Git Bash curl export                  | Passed                                                            | Exact command executes with quoted adversarial content; curl replaced by a local argument recorder |
| Final build bundle budget             | Passed: 769.4 KiB total JS, 228.9 KiB largest chunk, 46.9 KiB CSS | Budgets 900/400/120 KiB; measured fix-round `.next-review` output                                  |
| Responsive gate                       | Passed; final comparison 77%, hero 83%                            | Numeric advisories remain available to independent reviewer                                        |
| Impeccable detector                   | One run; `[]`                                                     | Static changed app/shared-UI targets; no second detector                                           |
| Browser confirmation                  | First fix round: 17 mobile / 16 representative desktop routes     | One H1, no measured horizontal document overflow; local fixture for protected surfaces             |

The initial 48-route desktop sweep and empty/viewer/error/denied states remain evidence. Mobile landing overflow was corrected; mobile workspace navigation now defaults closed. The missing canonical H1 anchor found in the first browser round was repaired in the independent review's first fix batch. `docs-search-proof-fixed.json` demonstrates both model-profiles search and Python quickstart fragment targets exist. The historical `docs-search-proof.json` records the earlier failure, not the current result. Three composed-page tests cover real titles and duplicate slugs.

The independent first review returned **fix**, identifying five material findings. All five were addressed in one batch: substantial display ink, warmer varied hero ground/violet supporting ink, explicit exact budget units, canonical title anchors, and compact mobile console/admin chrome. Tests and recaptures are recorded in [redesign-fix-round-1.md](redesign-fix-round-1.md). The same reviewer returned **ship**, scoring **all five fixes resolved**, with no material regression from the batch observed in supplied captures. [The verdict](redesign-fix-verdict-2026-09-27.md) covers those five scored fixes, not a whole-app guarantee. The original review and its limitations remain available.

Screenshots are under `apps/web/.impeccable/review`. The IAB full-page screenshot API generated duplicated rows and scaling errors, so those failed captures are not evidence. The current desktop/mobile full-document images are measured-scroll reconstructions of preserved native viewport frames, explicitly disclosed in the finish input and build-phase note. The desktop sticky section is assessed from its original frames, not repeated sticky positions in the atlas. Windows capture pixels differ slightly from CSS viewport dimensions. All required native screenshots were inspected directly or in labeled contact sheets. User viewport was restored to 1024×576. No visual failure is hidden behind a green test suite.

The QA fixture is loopback-only, nonpersistent and refuses every mutation. First-round mobile auth discovery-error screenshots are preserved under explicitly historical names; current `signin-mobile.png` and `signup-mobile.png` show configured forms. The final QA server uses the actual `HEIMDALL_CONSOLE_API_URL` variable, not the unsupported `HEIMDALL_GATEWAY_INTERNAL_URL` initially carried in a continuation note. That mismatch was corrected before protected-surface captures. No production configuration was changed.

Supplemental required behavior checks after the fix verdict, without further UI changes or a new design hunt: `responsive-extra.json` covers landing/docs/sign-in/tools/admin at 320, 768 and 1280 CSS pixels, with one H1 and no horizontal document overflow across 15 observations. `theme-persistence.json` and native `dark-home.png`, `dark-docs.png`, `dark-console.png` confirm dark mode survives navigation; light mode was restored. Native keyboard Tab exposed the skip link with a solid visible focus ring; Return reached #main, and the next Tab entered documentation navigation inside main. Screenshots/JSON are retained. These supplemental captures were not part of the independent five-fix verdict.

**Manual/device limits:** the IAB has no zoom or media-preference emulation API. Five native Ctrl+plus attempts left viewport/devicePixelRatio unchanged (`zoom-attempt.json`); 200% zoom is therefore **unverified**, not approximated by CSS rewriting. Ctrl+0 and temporary viewport reset were issued. Actual system-theme/reduced-motion preference emulation, assistive-technology output and real touch hardware remain manual pilot checks; their source/media rules, semantic accessibility tree and component tests do not substitute for that device evidence.

## Final design documentation

The skill's fresh documenter wrote [DESIGN.md](../../apps/web/DESIGN.md) with normative token frontmatter and all eight canonical sections, plus [design.json](../../apps/web/.impeccable/design.json) with schemaVersion-2 extensions and 10 source-grounded HTML/CSS snippets. YAML/JSON, source values, references, section order, snippet parsing and formatting were checked. Parent confirmation (`apps/web/.impeccable/review/verify-design-documentation.cjs` / `final-design-verification.json`) passed: 44 source-present colors, 11 typography roles, 8 sections, valid references and 10 component snippets. No app changes followed the scored fix batch. Build-phase finish recorded ship and closed review without forced gates. Task ledger and brain record local completion with the same limitations.

## Release gates preserved

Database-backed auth lifecycle and migrations, Google provider callback, production email, real catalog/evaluation eligibility, actual provider/classifier calls, Linux CI, project/license/legal decisions, usability pilot and founder release approval remain separate. Existing T040/T047/T052/T053 and FE061/FE062/FE075 statuses are not closed by this redesign. No credentials were entered through the browser, no paid calls were run, no SDK was published and no deployment was made. The USD 2 allowance remains untouched. Python/FastAPI migration has not started.

Budget seed reconciliation is an additional explicit activation prerequisite: `apps/gateway/migrations/0020_test_budget.sql` seeds cap_minor='2.00' under a USD 2 comment, although the domain exposes minor units. The frontend now labels exact minor units and explains USD 200 minor units = USD 2. No existing database cap is rewritten, no budget is raised, and real dispatch admission remains unverified. Repair/verify this before any paid provider, classifier or evaluation run.

## Baseline (chronological history)

- Existing worktree is substantially dirty; no unrelated work was discarded or committed.
- The current source inventory includes 38 page files, 11 public articles and one private article. Companion audit and 86 source hashes describe the pre-redesign code/text state.
- Command: pnpm --filter @heimdall/web test. Result: 12 test files, 66 tests passed, 24.87 seconds. This establishes the baseline suite, not a live database/account/provider workflow.
- Impeccable context launcher ran once with named landing target, resolving apps/web as project root. Missing product context was captured in apps/web/PRODUCT.md from previously confirmed founder facts and the approved brief.
- Relevant installed Next.js layout/font guidance and Impeccable init/new-work/craft-floor/visualize guidance were read. No CSP change, provider dispatch, ignored .env access, package publication, deployment or backend migration occurred.

## Workflow and direction

The founder selected “Generate visual mockups for approval first” through the structured question tool. The confirmed standing workflow is comp-first. Approval is pending; generating or viewing an image is not approval.

Grounded concepts were ordered before the actual roll:

1. Precision optical bench — physical requirements narrow a signal to one eligible path.
2. Signal patchbay — familiar routing families with clear connection ownership.
3. Kinetic type proof — a requirement changes the visible candidate composition.
4. Mixing desk — separate constraints and explicit commit, without claiming tool execution.
5. Transit information system — stable candidate/state columns; avoid fake live benchmark data.
6. Architectural model studio — a spatial arrangement with clear supporting detail.
7. Chromatic routing studio — precision color-grading instrumentation translated into one model-call selection journey.

Actual Impeccable roll: seed 243776e6, assigned index 7, persuade mode. Initial sandboxed network attempt produced no challenger catalog. The required same-seed escalated retry made the documented roll GET and returned the real catalog hand; it did not transmit project files, prompts, conversation or credentials. Pool c3b204a1eed6. User-pinned warm neutrals/orange/violet/no-green constraints override conflicting catalog materials.

Challenger evaluation is recorded in direction-options.json: creator-hardware bench remains competitive on audience identification; cityscape, industrial labels, centre-rail reference, fluid basin and split-flap board lose the full landing-page audience/clarity comparison. Their retained disciplines are synchronized motion, literal controls, evidence hierarchy, coherent material behavior and legible state updates. These are disciplines, not borrowed decorative motifs. The creator-hardware quality-bar hero was viewed as a craft reference; it is not a promised Heimdall screen.

## Mockups and approval

Generated through the built-in image tool, copied into project-owned apps/web/.impeccable/mocks/decision paths, inspected, with exact prompt files and prompt sidecars. Prompts are embedded in generated PNGs through Impeccable. Sidecars remain approved:false until the founder actually selects a direction/comp.

The original direction page ran at http://127.0.0.1:52656/ (key 10046d09). Its familiar-category selection was accidental: the founder said “i chose wrongly,” so it was revoked and the dependent variation producer was interrupted. The closed page could not be updated, so a fresh direction page was shown at http://127.0.0.1:52784/ (key 65b8025e). Its actual returned answer selected model-pick, Precision optical bench, with buildPath comp and no toggle change. This supersedes the accidental answer; it does not approve the final composition.

The chosen decision comp remains option one, unchanged. The comps build phase was opened for direction 243776e6, kind pick, before generating two further same-world composition variations in the build thread. apps/web/DESIGN.md records the selected visual world as provisional; final composition approval and implementation evidence remain pending. No unapproved canon variation is used as an implementation reference.

The completed composition round is shown at http://127.0.0.1:53017/ (key 3a0d9927): optical-original, optical-split and optical-panorama under apps/web/.impeccable/mocks/comps. The original is a copy of the chosen decision image, with no regenerated pixels. Both new variants use that image as their visual reference and preserve its world and real product text. The three images were inspected; their prompt sidecars are approved:false. Embedded prompts were read back and compared with the exact generation prompts; the Windows .cmd launcher truncated multiline prompt arguments, so the same verified engine was called directly to embed the complete strings. The scan reports three rasters and zero missing prompts. This metadata repair did not change image pixels. The browser shows the three-option page; final approval is still pending.

Known comp-stage caveats: the optical-bench generator used a distinct serif display despite the prompt's grotesk request; this was visible when selected and the composition variants preserve that visible character. Chromatic-studio small captions need stronger production contrast; its orange path has a subtle luminous edge. The developer-instrument first render had unintended transparency; its targeted native edit completed and the opaque final canvas was inspected. Production accessibility, responsive behavior, semantic controls, animation and SDK behavior cannot be established by raster mockups.

## Gates kept open

The founder approved optical-panorama through key 3a0d9927. RD002 is complete. Composition, measured spec (20 regions/14 measured text regions), generated-plate and first-viewport gates passed. The native cutout has genuine alpha, preserves white foreground and clear gaps, and was inspected on warm and dark grounds. The chosen initial asset retains the guide/leader; its later unnecessary edge-edit alternative is unreferenced. The original preview's apparent colored edges were invisible under normal alpha compositing; pixel QA found zero visible magenta pixels. Sources and exact prompts are retained.

The first viewport uses semantic HTML links, headings and copy, with the sculpture as an image. Full-page capture at 1505x1045 and an explicit --build argument were required: viewport-only screenshots were clipped to 996px, and advance without --build re-read the earlier plate-only capture. Hero passed at 83%, with advisory readings retained for polish. This is a hero match, not completed frontend approval. Web typecheck passed. Remaining sections, shared tokens/components, documentation repairs, auth/console/admin work, motion, responsive verification and independent finish review remain open.

Playfair Display and Biryani were selected by the skill's fingerprint ranking when no CLI-resolvable browser was available. Official Google Fonts TTFs and OFL licenses are locally stored with source URLs and SHA-256 hashes; API commit lookup was rate-limited, so the manifest records a dated main-branch snapshot. FontTools was unavailable; no WOFF2 conversion is claimed. next/font/local loads the actual TTFs without build/runtime external font requests. [Playfair OFL](https://github.com/google/fonts/blob/main/ofl/playfairdisplay/OFL.txt) and [Biryani upstream](https://github.com/typeoff/biryani) supply the font provenance.

Local auth/database, real Google callback, provider/classifier dispatch, catalog population, email delivery, legal/license and deployment gates remain unchanged. The USD 2 aggregate live inference/evaluation budget has not been used.
