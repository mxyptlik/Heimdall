# Heimdall redesign execution ledger

**Current master-scope reconciliation (2026-09-28):** [completion plan](master-prompt-completion-plan.md) and [report](master-completion-report.md) distinguish this ledger's historical local DONE status from outstanding acceptance. MC01–MC05/MC09 are locally DONE; MC06–MC08 remain blocked on disposable database, real device/browser checks and configured live services. This ledger does not certify whole-product or release readiness.

Started 2026-09-27. Owner: Codex. Authority: REDESIGN_HEIMDALL_MASTER_PROMPT.md and the founder's direct implementation instruction. The name, visual family, motion ambition, product boundaries and stack are confirmed. Historical frontend/backend release gates remain separate.

Status vocabulary: TODO, READY, IN_PROGRESS, BLOCKED, DONE. A checked box is DONE only with the evidence listed. Dependencies use the master prompt's RD001–RD025 DAG. Each card owns the listed paths, its complete assigned surface/state coverage, and focused verification; final evidence is recorded in redesign-verification-2026-09-27.md. No paid calls or publication are authorized.

| Card  | Status | Dependencies            | Owned paths / acceptance                                                                                                                     |
| ----- | ------ | ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| RD001 | DONE   | None                    | Audit/source snapshot and route inventory reviewed; baseline web 12 files/66 tests passed; existing dirty work preserved                     |
| RD002 | DONE   | RD001                   | Product truth captured; corrected optical-bench direction and centered panoramic comp explicitly approved; measured spec recorded            |
| RD003 | DONE   | RD001                   | content/brand-copy.md and surface strings; capability/claims evidence and precise terminology                                                |
| RD004 | DONE   | RD001                   | Semantic docs renderer; canonical H1/duplicate anchors verified by composed-page tests and browser search/direct fragments                   |
| RD005 | DONE   | RD002                   | Local licensed fonts loaded; warm shared light/dark tokens and variant typography implemented                                                |
| RD006 | DONE   | RD002,RD005             | Optical mark/outlined wordmark, icon/social kit, guide/gallery; 43 hashes, 8 brand tests, raster origin coverage verified                    |
| RD007 | DONE   | RD005                   | Shared accessible controls, exact copy, keyboard tabs and modal focus/inert behavior; regression suite passed                                |
| RD008 | DONE   | RD006,RD007             | public/auth/docs/console/admin shells; responsive navigation and context                                                                     |
| RD009 | DONE   | RD003                   | SDK/public examples and install guides; deterministic execution/schema/compile checks                                                        |
| RD010 | DONE   | RD005,RD006,RD007       | Inspected alpha sculpture, exact prompt provenance and native scroll geometry/depth; reduced-motion still fallback                           |
| RD011 | DONE   | RD003,RD008,RD009,RD010 | Approved panoramic hero, full landing/product sections and native scroll story; hero gate 83%, final review fixes resolved                   |
| RD012 | DONE   | RD003,RD008,RD009       | Models/trust/self-host/setup; truthful capability and first success                                                                          |
| RD013 | DONE   | RD003,RD008             | Support/status/changelog/legal; real channels and approval states                                                                            |
| RD014 | DONE   | RD004,RD008,RD009       | Docs shell/hub/search/reference; semantic reading hierarchy and composed/browser canonical-anchor verification                               |
| RD015 | DONE   | RD003,RD009,RD014       | Public articles/integration guides; examples checked with real SDK/local transports, private content excluded, 13 pages current              |
| RD016 | DONE   | RD003,RD008             | Auth forms/pages; safe destinations, phases, resend/cooldown/errors                                                                          |
| RD017 | DONE   | RD008,RD016             | Workspace onboarding/applications/keys/connections; real mutations and scope                                                                 |
| RD018 | DONE   | RD003,RD007,RD008,RD017 | Models/policies/tools; evidence, comparison, import fidelity                                                                                 |
| RD019 | DONE   | RD007,RD008,RD017,RD018 | Preview/playground; request shape, output, cancellation and terminal meaning                                                                 |
| RD020 | DONE   | RD003,RD008,RD017       | Requests/detail/usage/billing; filters, money and simulated funding                                                                          |
| RD021 | DONE   | RD003,RD008,RD017       | Team/settings/customer support; permissions, unknown states, lifecycle                                                                       |
| RD022 | DONE   | RD003,RD008,RD020,RD021 | Admin pages; actual metrics/controls, precedence and operator guards                                                                         |
| RD023 | DONE   | RD011–RD022             | Shared/system states, transactional text/metadata/indexes; complete coverage                                                                 |
| RD024 | DONE   | RD023                   | Web 110 tests, 51-route build; docs/schema/format/budgets current; bounded desktop/mobile/state browser evidence and independent fix verdict |
| RD025 | DONE   | RD024                   | Independent five-fix ship verdict; token-bearing DESIGN.md/design.json verified; brain, ledgers and handoff synchronized                     |

## Evidence and unresolved work

- Context launcher ran once with target apps/web/src/app/page.tsx; project root resolved apps/web. Missing PRODUCT.md is now captured from already confirmed founder facts. No current DESIGN.md was found.
- Before-product/root-cwd concept-seed invocations correctly refused to roll. The actual roll ran from apps/web after product capture, with seed 243776e6 and assigned grounded index 7. Restricted-network attempt was degraded; the required same-seed network retry succeeded against the catalog (pool c3b204a1eed6). The shortlist, comparisons and choices are recorded in apps/web/.impeccable/direction-options.json and the verification record.
- **Founder workflow answer:** “Generate visual mockups for approval first.” Stored comp-first in apps/web/.impeccable/config.json. This is an explicit answer, not an inferred default. Visual implementation now depends on the requested mockup approval; no UI file has been edited.
- Baseline web suite: 12 files / 66 tests passed. Existing source audit covers 38 page sources, 11 public articles plus one private article, and 86 source hashes.
- Added pinned marked 18.0.14 as a prepared docs dependency after verifying its registry version. Parser/renderer implementation has not started; no claim is made that adding a dependency repairs Markdown rendering.
- Direction mockups were generated by the skill-authorized asset producers. The familiar-category answer was accidental and revoked; dependent generation was interrupted. The reopened page at http://127.0.0.1:52784/ (key 65b8025e) returned the corrected selection: Precision optical bench, comp-first. Its unchanged decision comp is compositional option one. Two same-world variations are generated by the build thread after opening the comps phase. Final composition approval is still pending; no UI code was changed. These are development review pages, not product pages or deployed services.
- Database/Google/provider/email/legal/license/deployment gates are independent of keyless local redesign completion and must not be falsely closed.
- Composition round ready: original, split and panoramic optical-bench layouts are shown at http://127.0.0.1:53017/ (key 3a0d9927). All three remain unapproved pending the founder's final choice. Exact prompt read-back checks and the three-raster provenance scan passed. The comps phase is open and no visual implementation is claimed.

## Definition of done

Each card needs its completed output, meaningful relevant checks, source/route coverage and honest limitations recorded. RD024 requires source and browser evidence; RD025 requires the skill's independent finish review and token-bearing design documentation. Existing FE/T cards are updated only if their actual acceptance evidence changes.

## Implementation checkpoint — 2026-09-27

The earlier evidence bullets above are chronological history, superseded by the approved panoramic composition and subsequent implementation. Shared tokens/theme, full landing draft, semantic docs and source-backed examples, public secondary surfaces and auth phases are implemented but await complete state/browser verification. Docs tests 17 passed, SDK TS 33 passed and Python public examples 2 passed. Auth runtime wiring defects were repaired; session-only and discovery regression checks are being added. Existing snippet-test location assumptions require correction; no full-suite pass is claimed. Console navigation, settings unknown states, stream terminals and asset export integrity remain active work.

Subsequent checkpoint: web tests passed 13 files / 84 tests; UI tests passed 9 tests; the production build produced 50 routes. Focused gateway session-wiring and usage tests passed 16 tests, including decimal cost aggregation. These checks preceded newer frontend edits and are historical evidence, not final verification. Gateway typecheck and module boundaries passed (222 source files). FontTools was installed temporarily and used to produce portable outlined font lettering; the earlier unavailable-tool note is superseded. Remaining work includes complete surface/state coverage, final brand/documentation records, bounded production-browser checks and the independent finish handoffs. All affected cards stay IN_PROGRESS until their acceptance evidence is complete.

## Earlier final-build checkpoint — 2026-09-27

All RD003 and RD005–RD023 outputs are implemented except RD004/RD014/RD015, which remain IN_PROGRESS for the composed documentation-title anchor defect found in browser confirmation. Earlier unfinished descriptions are historical; current evidence is in redesign-verification-2026-09-27.md. Final local checks, independent finish review and design documentation are being completed under RD024/RD025. No release or live provider/auth claim follows from these statuses.

## Completed local redesign — 2026-09-27

RD001–RD025 are DONE at the implemented/local-verification scope recorded here. Canonical documentation title anchors are repaired and browser/composed-page checks pass. The independent first review returned fix; its same reviewer scored all five batched repairs resolved and returned ship **for those five fixes only**. The required documenter produced token-bearing `apps/web/DESIGN.md` and schemaVersion-2 `.impeccable/design.json`; source-token/reference/format checks pass. All Impeccable build phases are closed without forced gates.

Final web suite: 20 files / 110 tests; production build: 51 routes; bundle within budgets. Browser/source/test evidence and precise capture limits are in [the verification record](redesign-verification-2026-09-27.md). Native responsive checks include 320/390/768/1024/1280/1440px representative surfaces; theme persistence and keyboard skip navigation are checked. Actual 200% zoom, system/media-preference emulation, assistive technology and physical touch remain manual/device pilot checks because this browser lacks those controls. DONE does not mean those unsupported checks or real database/auth/provider/release gates passed.

Remaining activation and backend issues, including the minor-unit budget seed/dispatch reconciliation, are prioritized in [the handoff](redesign-handoff-2026-09-27.md). Existing FE/T release cards and V2 deferrals remain unchanged. No paid calls, deployment, publication, Git commit/push or Python migration occurred.

## Current-screen follow-up and reconciled evidence

The founder's subsequent all-screen Impeccable review reopened the specific RD008/RD011/RD012/RD014/RD016–RD022 mobile, recovery, first-execution, unit and story gaps. These were tracked independently in the [IR ledger](impeccable-refinement-plan-2026-09-27.md), rather than interpreting the historical ship-for-five-fixes as comprehensive completion. Shared repairs and the deterministic five-stage narrative are implemented and locally verified; the final same-reviewer verdict scores its two material repairs and requested archive framing resolved. Current [report](impeccable-refinement-report-2026-09-27.md), [verification](impeccable-refinement-verification-2026-09-27.md) and [39-source matrix](impeccable-refinement-surface-matrix-2026-09-27.md) supersede earlier counts/captures for this follow-up. Required documentation verification passed; IR008 and all preceding IR blocks are locally DONE. No manual/device or live release acceptance is inferred from the RD/IR local statuses.
