# Heimdall redesign — first fix round

2026-09-27. This supplements the original finish-review packet and preserves its historical evidence. The same reviewer must score the five original material fixes against the refreshed captures; it is not a new whole-app review.

## Changes and evidence

1. **Display ink:** the existing licensed Playfair face now uses weight 600, a more compact 7.4cqw headline with -.035em tracking, and a 4.4cqw continuation heading. The approved centered composition and natural mobile wrapping remain.
2. **Studio ground and supporting ink:** the hero field now softly varies from #faf6f1 to #f4f0ea. Intro/continuation copy uses violet-dark #544761. Scoped dark variants preserve contrast. Accessible orange controls and caption ink remain.
3. **Budget units:** admin overview/budget displays exact values with the explicit currency **minor units** label. The form advertises USD minor units, explains that 200 minor units equals USD 2, and preserves decimal strings without rounding. Tests prove the composed page labels 200 and .001 correctly and the actual action forwards 200.000000001 unchanged with its CSRF header.
4. **Documentation anchors:** the separate article H1 uses the parsed canonical ID. Tests cover two real articles and a duplicate heading slug. Browser search on model profiles and direct fragment navigation on Python quickstart both reach a real target (`docs-search-proof-fixed.json`, target:true).
5. **Mobile operation chrome:** account details/signout move inside the existing native workspace/platform menu on mobile; role/workspace/theme remain available. At the supplied 390px viewport, console/admin H1 positions are approximately 178/169px, previously 370/445px. The expanded menu capture demonstrates access to the account/navigation controls. Form actions and permission guards are preserved.

Source paths: `apps/web/src/components/home-hero.module.css`, `console-navigation.tsx`, `console-shell.tsx`; `apps/web/src/app/console.css`, `admin/layout.tsx`, `admin/page.tsx`, `admin/budget/page.tsx`, `operator-actions.ts`, `docs/[...slug]/page.tsx`. Meaningful regression tests: `apps/web/test/doc-page-anchors.test.tsx`, `operator-budget-units.test.tsx`, existing console contracts.

## Refreshed capture authority

Root: `C:/Users/User/Desktop/Heimdall/apps/web/.impeccable/review/`.

All original named screenshots have been recaptured over the same files, including `desktop.png`, `mobile.png`, `desktop-viewport.png`, `user-1024.png`, all 11 desktop and 13 mobile native scroll frames, and secondary desktop/mobile route captures. `inspection-sheet-0.png` through `inspection-sheet-5.png` are refreshed contact sheets. `admin-budget-desktop.png` and `console-mobile-menu-open.png` add focused evidence.

The atlases are measured-scroll reconstructions with original frames and JSON scroll positions retained. They are not untouched full-page screenshots. Native frames remain primary evidence; sticky scroll-state repetition in the atlas does not mean duplicate DOM content. Viewport overrides have been reset.

Mobile auth now shows the configured forms. Earlier discovery-error screenshots are explicitly preserved under `signin-discovery-error-mobile.png` and `signup-discovery-error-mobile.png`; these historical files are not the current form evidence.

Read-only DOM sweeps: `fix-round-1-desktop.json` (16 surfaces), `fix-round-1-mobile.json` (17 surfaces), no measured horizontal document overflow. Actual paired comparison: `diff/fix-round-1/`, report overall 0.7784; numeric drift is not a reviewer verdict. Previous hero comparison remains `diff/hero/`.

## Verification and limits

- Web suite: **20 files, 110 tests passed**, `fix-round-1-tests.log`.
- Production build: **51 routes**, type validation passed, `fix-round-1-build.log`.
- Focused composed-page/action/navigation tests: 8 passed; web typecheck passed.
- Bundle: 769.4 KiB total JavaScript, 228.9 KiB largest chunk, 46.9 KiB CSS; within 900/400/120 KiB budgets.
- Asset origin scan: 18 shipped PNGs, zero missing origin records. Source/public metadata repaired without changing pixels; 43 asset hashes recorded and 8 brand tests passed. Native generated plate retains its original exact generation prompt; authored SVG raster exports record actual source/rasterization provenance.
- No second detector, new self-QA hunt, paid call, database mutation, credentials read, release, commit or publication.

**Existing backend budget seed discrepancy remains a live-activation blocker:** migration 0020 seeds cap_minor='2.00' while its comment calls this USD 2. The domain calls these minor units. This round makes the UI units explicit, but does not rewrite existing caps or certify enforcement around real dispatch. Reconcile the seed, configured units and dispatch admission before enabling paid tests. No cap was raised.

The loopback preview on port 3100 uses a nonpersistent fixture on 4181 for protected surfaces; writes fail 501 and no inference is performed. It proves presentation, not real authentication/provider workflows. Unsupplied dark/zoom/live captures remain outside the independent review's scope. All pre-existing live release gates remain open.

## Requested verdict

Re-read the same screenshot files from the original review. Score each original material fix resolved, partial or unresolved from visible/source evidence. Report at most three regressions introduced by this batch, without a new hunt. Return `verdict`, `remaining`, and the recomputed disposition. A ship verdict here covers the five scored fixes only.
