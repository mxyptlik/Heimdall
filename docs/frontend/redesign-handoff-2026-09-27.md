# Heimdall frontend redesign handoff

The founder-approved Precision optical bench world replaces the green identity across public pages, authentication, documentation, workspace console and platform admin. The existing TypeScript gateway and contracts remain in place; the later Python/FastAPI migration has not begun.

Latest evidence is the [current-screen review and repair report](impeccable-refinement-report-2026-09-27.md), its [IR ledger](impeccable-refinement-plan-2026-09-27.md) and [verification](impeccable-refinement-verification-2026-09-27.md). That follow-up found and repaired additional mobile/recovery/first-request/story inconsistencies after the earlier five-fix verdict below. Current source coverage is 39 page sources, 51 narrow destinations; current build is `.next-refinement-finish` with 52 generated routes, web123/UI9 regression tests and final responsive12 confirmation. The same independent reviewer scored its named final repairs resolved. Earlier test totals/captures below are historical evidence, not the latest whole-surface certification.

## What changed

- Warm stone/ivory, orange actions and restrained violet, locally bundled licensed Playfair Display/Biryani, original optical branding and sculpture.
- A centered panoramic landing composition with native scroll-linked bench depth and routing explanation; reduced-motion gets readable still content.
- Product-specific copy distinguishes model selection/invocation from tool visibility and execution, provider declarations from measured eligibility, and synthetic/demo data from live capability.
- Semantic documentation with parsed Markdown, search, canonical title/deep anchors, readable code/tables, copy controls and source-backed Python/TypeScript examples.
- Shared accessible controls, dialog focus/keyboard handling, auth phases, compact mobile navigation, workspace context and permission-aware console/admin states.
- Practical console repairs include request exports, exact costs/unknowns, stream terminal handling, tool import/export truth and diagnostic/setup messaging. Existing contracts and permission checks remain authoritative.

Detailed source/evidence: [verification](redesign-verification-2026-09-27.md), [38-source route/state matrix](redesign-surface-matrix-2026-09-27.md), [task ledger](redesign-execution-plan.md), [original finish review](redesign-finish-review-2026-09-27.md), [first fix batch](redesign-fix-round-1.md), [same-reviewer verdict](redesign-fix-verdict-2026-09-27.md). All five fixes were scored resolved; ship covers those scored fixes only. The required documenter completed [DESIGN.md](../../apps/web/DESIGN.md) and [design.json](../../apps/web/.impeccable/design.json), with source-token/reference/format verification. RD001–RD025 are complete at their recorded local scope, without closing live/manual release gates.

## Inspect the design locally

The current visual preview is **http://127.0.0.1:3100/**. It uses an isolated `.next-refinement-finish` production build and a nonpersistent loopback fixture at port 4181 for protected surfaces. Public pages render the actual frontend. Console/admin data are clearly synthetic. All fixture writes return 501; no real account or inference is created. This is a design preview, not a live integration environment.

Native captures and measured-scroll atlases are in `apps/web/.impeccable/review`. `desktop-viewport.png`, `home-mobile.png` and `user-1024.png` are actual viewport captures. The atlases are disclosed reconstructions; retained original scroll frames are authoritative. Browser viewport overrides were reset.

For a real local account journey, follow [the Git Bash startup guide](../history/local-development-git-bash.md) and [environment reference](../history/environment-variables.md). Use the real gateway URL at **build time and start time**; Next rewrites are baked into the build. Do not reuse the review/refinement build directories for real account testing because they point to the fixture.

With your real local gateway already configured/running on 8080, these Git Bash frontend commands build a separate ordinary production preview:

```bash
cd /c/Users/User/Desktop/Heimdall
HEIMDALL_CONSOLE_API_URL=http://127.0.0.1:8080 pnpm --filter @heimdall/web build
HEIMDALL_CONSOLE_API_URL=http://127.0.0.1:8080 pnpm --filter @heimdall/web start
```

Open **http://localhost:3000/**. Do not mix localhost and 127.0.0.1 during an authentication journey; cookies and Google callback configuration must agree with the chosen origin. Console OTP delivery is temporary/local and must not be enabled in production. This handoff has not started Docker or exercised Google login.

## Verified locally

The final fix batch passed **20 web test files / 110 tests**, web TypeScript validation and a **51-route production build**. The bundle remains within its configured limits (769.4 KiB JavaScript total, 228.9 KiB largest chunk, 46.9 KiB CSS). Docs generation and console schema checks are current, and scoped formatting passes. Earlier root checks passed (234-source boundary scan, 17 boundary self-tests, repository suite 663 passed / 212 skipped); skipped database-dependent tests remain unverified.

Composed-page tests and browser interactions confirm title anchors on model profiles and Python quickstart. Desktop/mobile evidence includes public, configured auth forms, docs, console/admin and empty/error/permission states. Independent review scope and capture limitations remain explicit; passing tests do not certify every live workflow.

Additional behavior checks cover representative routes at 320/768/1280px, dark-theme persistence and keyboard skip navigation. The in-app browser did not respond to native zoom shortcuts and exposes no zoom/media-preference emulation API; actual 200% zoom, system/reduced-motion preference emulation, screen-reader output and physical touch checks remain in the human/device pilot. Temporary viewport/theme settings were restored. These supplemental checks did not expand the independent review verdict's scope.

## Outstanding activation work, in priority order

1. **Paid-test budget safety:** reconcile `apps/gateway/migrations/0020_test_budget.sql`'s cap_minor='2.00' with canonical USD minor units (USD 2 = 200 minor units), inspect existing database caps, and verify real provider/classifier/evaluation dispatch is covered by admission/reservation/settlement. No cap was raised by the redesign. No paid run should precede this check.
2. **Real backend/auth verification:** run migrations and database-dependent tests against a disposable database; test password signup, log-delivered verification/recovery, sessions and operator bootstrap. Configure Google credentials and exercise its actual callback separately.
3. **Live routing readiness:** populate/publish source-backed model profiles, establish measured eligibility/policy floors, configure a provider connection and the classifier implementation, then verify one authorized request within the aggregate USD 2 allowance. Synthetic catalogs cannot satisfy this gate.
4. **Existing engineering gates:** complete the recorded DSH continuation/Windows harness verification and Linux CI requirements, evaluation/provider acceptance, and re-status outstanding code-review findings using actual evidence. This redesign does not close them.
5. **Product/release gates:** real email delivery, retention/legal/license decisions, deployment secrets/domain, human usability pilot and explicit founder release approval. Billing remains mock; SDK registry publication remains a separate authorized release task.

These preserve existing T040/T047/T052/T053 and FE061/FE062/FE075 release gates. Existing deferred work remains deferred. See the project's activation checklist and review register for acceptance details; the checklist's older identity-provider assumptions must be read together with the current password-auth startup guide and auth decision record.

## Asset maintenance

Brand sources and licenses are under `design`; delivered assets are under `apps/web/public/brand`. `design/assets-manifest.json` records current source integrity. Original generated artwork retains its exact prompt; authored SVG-to-PNG exports retain source/rasterization origin metadata. Do not regenerate raster exports without restoring their origin metadata and recomputing the manifest with `design/scripts/record-assets.mjs`. Re-run brand integrity tests after asset changes. Raster origin coverage for this handoff: 18 shipped PNGs, zero missing origin records.

No paid calls, credentials disclosure, database budget mutation, SDK publication, deployment or Git commit/push occurred in this redesign. Unrelated local work was preserved.
