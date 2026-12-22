# WebGL, component-system and SDK-docs handoff (W19)

Date: 2026-09-28. This is the record another developer needs in order to review,
run and continue this workstream. It separates **what is locally complete and
verified** from **what still needs an external input or a live environment** — the
two are never merged.

Ledger: [webgl-component-docs-implementation-plan.md](webgl-component-docs-implementation-plan.md)
(W01–W19 with per-block evidence). Execution history and decisions: `brain.md`.

## 1. What changed, and why

| Area                      | Change                                                                                                                                                                                                                                                                                                      | Why                                                                                                                                                                                                                                                                                                                                                     |
| ------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **WebGL scene**           | New `routing-scene.tsx` + lazy `routing-scene-boundary.tsx`; three 0.186.1, **no react-three-fiber**                                                                                                                                                                                                        | The brief required a real WebGL scene. It was built **twice**: the R3F version produced an 899 KB chunk (**237 KiB gzipped**) and was rejected on that measurement; the same scene against three directly is **132 KiB gzipped**, inside the ≤150 KiB budget. R3F earned nothing for a handful of meshes.                                               |
| **Tailwind**              | 4.3.3 + `@tailwindcss/postcss`, `@theme inline` bridging the existing tokens, `@layer components` for the shared console classes                                                                                                                                                                            | Replaces the split CSS. `inline` means one utility resolves to `var(--token)`, so a class adapts across light/dark/system with no `dark:` duplication.                                                                                                                                                                                                  |
| **CSS cascade**           | The legacy sheet is wrapped in `@layer legacy`, ordered **below** utilities                                                                                                                                                                                                                                 | **The most consequential defect found.** Unlayered CSS beats layered CSS regardless of specificity, so `a { color: var(--accent) }` was silently defeating every Tailwind utility — a primary button rendered with an invisible label.                                                                                                                  |
| **Docs languages**        | `code-language.ts`, `code-panes.tsx`, `highlight.ts`                                                                                                                                                                                                                                                        | Four labels only: Python, Python-async (a _variant_), TypeScript, API-as-HTTP (**not** an SDK). First-party tokeniser instead of a highlighter dependency.                                                                                                                                                                                              |
| **Docs rendering**        | `markdown.ts` + `markdown-content.tsx`                                                                                                                                                                                                                                                                      | Fenced code must become a real copyable, syntax-coloured block. Losslessness asserted across all 13 articles.                                                                                                                                                                                                                                           |
| **Library audit**         | [component-adoption-matrix.md](component-adoption-matrix.md)                                                                                                                                                                                                                                                | One row per component and shared export. **Watermelon and Componentry are MIT and adoptable**; **ObsidianUI is adapt-only** (its `v-prism` fetches geometry and textures from a remote CDN); **Unlumen is adoptable for free items** — the founder clarified Heimdall is not redistributed, so the earlier rejection was over-strict and was corrected. |
| **Bugs found by testing** | Usage reader selected a non-existent column and mishandled `undefined`; migration 0010 omitted the `closed` status; `/v1/admin/*` publish returned a false success; `reserveBudget` did not compare the cap; a fixture test replaced removed; parser hang; IPv6 SSRF bypass; cross-tenant invitation revoke | Each is recorded with its fix and its regression test. Three were found by _not trusting the test suite_ — the browser pass, the independent review and the security scan.                                                                                                                                                                              |

## 2. Commands and results

```bash
pnpm typecheck                                   # clean
pnpm lint                                        # clean
node scripts/check-boundaries.mjs                # 252 source files
pnpm --filter @heimdall/docs check               # 13 pages up to date
pnpm --filter @heimdall/web build                # green
pnpm bundle:budget                               # see §4
TEST_DATABASE_URL=…:5434/heimdall_test pnpm test # 896 tests / 104 files
pnpm --filter @heimdall/web test                 # 176 tests / 29 files
pnpm --filter @heimdall/sdk test                 # 34 tests
```

Python SDK: `PYTHONPATH=src python -m unittest discover -s tests -p 'test_*.py' -t tests` → **14 tests OK**.

## 3. Visual and browser evidence

| Artefact                                                   | Path                                                                           |
| ---------------------------------------------------------- | ------------------------------------------------------------------------------ |
| Browser acceptance pass (routes, Lighthouse, WebGL, no-JS) | [webgl-w17-acceptance-evidence.md](webgl-w17-acceptance-evidence.md)           |
| Design brief and scene specification                       | [webgl-design-brief-and-scene-spec.md](webgl-design-brief-and-scene-spec.md)   |
| Component adoption matrix                                  | [component-adoption-matrix.md](component-adoption-matrix.md)                   |
| Independent review findings                                | [webgl-w18-review-findings.md](webgl-w18-review-findings.md)                   |
| Security scan findings                                     | [webgl-w18-security-scan.md](webgl-w18-security-scan.md)                       |
| Baseline (pre-work) record and source hashes               | [webgl-w01-baseline.md](webgl-w01-baseline.md)                                 |
| Layer-ownership audit of the migrated component classes    | [webgl-w15-layer-ownership-audit.md](webgl-w15-layer-ownership-audit.md)       |
| Landing hero conversion and its verification               | [webgl-w14-hero-conversion-evidence.md](webgl-w14-hero-conversion-evidence.md) |
| CSS removal, the breakpoint hole and the pruning method    | [webgl-w16-css-removal.md](webgl-w16-css-removal.md)                           |
| Two console screens that called endpoints nobody wrote     | [console-missing-endpoints.md](console-missing-endpoints.md)                   |

**Lighthouse on `/product` and `/docs`: Accessibility 100, Best Practices 100, SEO 100, zero failures.**
**WebGL verified live:** a real `webgl2` context, non-zero canvas, stage controls updating a live region.
**No-JS verified from the server HTML:** `/product` contains the still plate and **no `<canvas>` and no three reference**.

## 4. Measured performance

| Measure                              | Value              | Budget |
| ------------------------------------ | ------------------ | ------ |
| Total JavaScript                     | **413.0 KiB gzip** | 520    |
| Largest chunk (the lazy WebGL scene) | **132.3 KiB gzip** | 170    |
| Total CSS                            | **11.6 KiB gzip**  | 30     |

Sizes are **gzipped**, because that is what crosses the network; the checker prints the
raw figure too. The earlier raw-byte budgets were replaced, and that change is
documented rather than quiet: raw overstates transfer cost and would have obscured
the measurement that decided the scene (237 KiB vs 132 KiB gzipped).

## 5. How to open the local preview, including the console

The public pages need no gateway.

```bash
pnpm --filter @heimdall/web build
pnpm --filter @heimdall/web exec next start --port 3211
# then open http://127.0.0.1:3211/product for the WebGL scene
```

**The console and admin surfaces need a gateway and a session**, and both can be run
locally with configuration that is development-only and refused in production:

```bash
node "$TEMP/opencode/heimdall-dev-run.mjs" <repo> migrate   # create the schema first
node "$TEMP/opencode/heimdall-dev-run.mjs" <repo> bootstrap-example  # publish fixture catalog
node "$TEMP/opencode/heimdall-dev-run.mjs" <repo> serve     # http://127.0.0.1:8080
```

The launcher lives in the temp directory, not the repository, and sets
`HEIMDALL_PASSWORD_AUTH=true` with `HEIMDALL_EMAIL_DELIVERY=console` (the six-digit code is
written to the gateway log), `HEIMDALL_IDENTITY=local-test`, `HEIMDALL_OPERATOR_BOOTSTRAP_EMAILS=dev@heimdall.test`,
`HEIMDALL_ALLOW_FIXTURE=true` and `HEIMDALL_JUDGE=unavailable`. The gateway _refuses_ the
two development-only settings when `HEIMDALL_ENVIRONMENT=production`.

**Admission stays on its fail-closed default** (`invite-only`); one address is added to the
allowlist rather than switching registration to open. Accounts are created through the real
signup → email-verify → login flow, never by inserting rows.

That is how all twenty console and admin routes were verified in a browser, and it is why
W17's "console/admin browser verification" is no longer gated on an identity provider — only
on a browser window that is visible, since a hidden tab defers hydration and every streaming
route then stalls.

## 6. Locally complete vs externally gated

**Locally complete and verified** (no external input needed):

- The WebGL scene, its lazy boundary, fallbacks and disposal.
- The Tailwind foundation, theme bridge and layer ordering.
- The docs language switcher, syntax colouring and article renderer.
- Every public sub-page migrated; the console/admin shared styling moved into Tailwind.
- The shared console/admin component classes are Tailwind-owned, **and audited**: the layer-ownership check from the same work found and fixed a notice border/radius change, a role font-size change, a cards-below-640px padding regression, a split-owned button, and a `translate`-vs-`transform` press-state doubling.
- The landing **hero** converted off its 565-line CSS module and verified pixel-identical
  at the mobile breakpoint, with the desktop branch checked at declaration level (the
  desktop viewport itself is not reachable here — see the evidence record).
- The gateway fixes listed in §1, each with a regression test.
- **All twenty console and admin routes verified in a browser**, which is also how two
  screens that had never worked were found: `/console/models` and `/console/connections`
  called endpoints that were never registered, so both answered 404. Fixed, and covered by
  three route-level tests — see [console-missing-endpoints.md](console-missing-endpoints.md).
- **The console and admin content typography is Tailwind-owned**, moved into
  `@layer components` with zero computed-style differences measured across ten routes.
- **A 1px breakpoint hole was found and fixed** across the whole landing migration:
  `max-[900px]:` compiles to `width < 900`, so pairing it with `min-[901px]:` left exactly
  900px with neither branch — a broken hybrid at that width, not a shifted breakpoint.
- **The token manifest is verified rather than asserted**: a test compares the delivery
  copy's recorded SHA-256 against the master file, and was checked in both directions.
- **The budget hard cap is now cumulative, including against in-flight work** — held before
  dispatch, released by `finally` + lease + sweep, with a 20% overspend allowance.
- **Sign-out exists everywhere a session can be**, and revokes server-side rather than only
  clearing the cookie.
- Lighthouse 100/100/100 on two representative public routes; 15 public routes and 20
  console/admin routes with exactly one `h1`, a main landmark and no horizontal overflow.

**Externally gated — not claimed complete:**

| Item                                                                          | Needs                                                                                                                                                          |
| ----------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Console and admin **browser** verification                                    | **Done via the local development auth path** (see §5); real OIDC sign-in is still FO-01                                                                        |
| Live provider inference                                                       | Provider credentials (FO-07); USD 2 budget untouched                                                                                                           |
| Real sign-in, email delivery                                                  | FO-01 / FO-04                                                                                                                                                  |
| Deployment, container image                                                   | FO-05; no container engine here                                                                                                                                |
| Field LCP/INP/CLS                                                             | A deployed origin                                                                                                                                              |
| Real 200% zoom, live reduced-motion and context-loss, mobile device emulation | Tooling/hardware not available here                                                                                                                            |
| Screen-reader walkthrough, usability pilot                                    | A person                                                                                                                                                       |
| The plugin's HTML report renderer                                             | **Run 2026-10-06** against a reconstructed `report.md`; artifact under `docs/frontend/evidence/`. The scan stays labelled scoped for **coverage**, not tooling |
| Strict concurrent budget enforcement under load                               | A load test against a deployed origin; the semantics are implemented and unit-verified                                                                         |
| MC06–MC08 and the RD/IR/MC records                                            | Unchanged by this workstream; **not** silently closed                                                                                                          |

**The budget cap is now enforced cumulatively, including against in-flight work.** It used
to seed a zeroed ledger per request, so N simultaneous requests each observed the same
headroom. Budget is now **held before dispatch** and released on every path, with a 20%
overspend allowance. The release story is the part that matters: `finally` for every normal
path, a **lease** (`expires_at`) so a reservation leaked by a killed process stops counting
with no process running to notice, and a sweep at startup to clear lapsed rows. Verified at
three levels plus against the live gateway — see `brain.md` `BUDGET-P1-RESERVATION-20260928-01`
and `INVOCATION-STORE-ADAPTER-20260928-01`.

**Sign-out was broken in three ways and one of them was a security defect.** It was
**absent from the console above 800px** (not hidden — not in the DOM), absent from the public
chrome entirely, and the logout route **cleared the cookie without revoking the session**
while its own comment claimed otherwise. Revocation is now verified in `identity.sessions`
rather than inferred from the screen — see `brain.md` `SIGNOUT-FIX-20260928-01`.

## 7. What is deliberately left

| Item                               | State                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| ---------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **W14** landing                    | **Done.** Hero, editorial sections, routing story and theme toggle are all on utilities; only `heimdall-button` (a shared component style) and `heimdall-sr-only` remain.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| **W15** remainder                  | **Done.** `heimdall-console-main` (31 rules) was the last compatibility layer; it now lives in `@layer components` with `@apply`, so Tailwind owns it. `heimdall-surface-*` was removed earlier in W16.                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **W16** CSS removal                | **Done, including preflight.** 258 rules removed across three passes; `globals.css` 1679 → 613 lines, `console.css` 462 → 80. Preflight is imported and was verified by a **settled two-build comparison** across three routes: `font-bold` stated on every heading that relied on the user agent's bold, the anchor underline restored in `base` after the reset, and the only remaining computed differences are preflight's zero-width `border-style` normalization plus replaced-element defaults (one inline diagram loses a few px of baseline gap). Total CSS 14.8 → **12.5 KiB gzip**. Method and classification: [webgl-w16-css-removal.md](webgl-w16-css-removal.md) §13. |
| **W18** security scan coverage     | The gateway backend was deep-reviewed in full; the web/SDK remainder was not swept file-by-file, so the scan stays labelled scoped. All four findings are fixed, the currency residual is closed, and the plugin's HTML report renderer was run 2026-10-06 against a reconstructed `report.md` (artifacts under `docs/frontend/evidence/`).                                                                                                                                                                                                                                                                                                                                         |
| Single place for placeholder links | `apps/web/src/lib/site-links.ts` — every `PLACEHOLDER_*` value, replace there. **Observed consequence of leaving one unreplaced:** a placeholder href is a live `<a>`, so it navigates to the placeholder domain and fails (`ERR_TUNNEL_CONNECTION_FAILED`), leaving the visitor on a browser error page rather than in the app. One probe tab was lost that way during this workstream.                                                                                                                                                                                                                                                                                            |
