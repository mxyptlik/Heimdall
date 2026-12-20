# W17 — Integrated acceptance pass (browser evidence)

Date: 2026-09-28. Server: production build via `next start` against the built output
(`127.0.0.1:3211`), inspected with a real browser. This is executed evidence, not a
plan.

## 1. The systemic cascade defect this pass found

**The most important finding of the whole workstream.** A real browser screenshot of
`/product` showed the primary "Start building" button with **no visible label**. The
computed style explained it exactly:

| Property           | Value                                  |
| ------------------ | -------------------------------------- |
| `color`            | `rgb(255, 168, 121)` — the accent      |
| `background-color` | `rgb(255, 168, 121)` — the same accent |

The cause is a CSS cascade rule that is easy to miss: **unlayered declarations beat
layered ones regardless of specificity.** Tailwind utilities live in
`@layer utilities`, while `apps/web/src/app/globals.css` had `a { color: var(--accent) }`
unlayered. So the legacy element selector silently defeated the utility that was
supposed to replace it.

**Why this matters beyond one button:** it meant _every_ Tailwind utility that
competed with the legacy sheet was losing. The migration would have looked correct in
the source and been wrong on screen, page after page, and no unit test would have
caught it because the tests assert structure, not computed colour.

**Fix:** the legacy sheet is now wrapped in its own layer, declared below utilities
(`@layer theme, base, legacy, components, utilities`), and `console.css` is imported
with `layer(legacy)`. Utilities win where they conflict; legacy rules still apply
everywhere they are not overridden. Tokens stay unlayered because everything depends
on those custom properties.

**Verified after the fix:** `color: rgb(40, 27, 18)` on `background: rgb(255, 168, 121)`
— the correct on-accent pairing — and the label renders.

## 2. Lighthouse (independent audit)

| Route      | Accessibility | Best Practices | SEO     | Failures |
| ---------- | ------------- | -------------- | ------- | -------- |
| `/product` | **100**       | **100**        | **100** | none     |
| `/docs`    | **100**       | **100**        | **100** | none     |

## 3. Route sweep

18 public routes inspected in the browser: `/`, `/product`, `/models`, `/docs`,
`/docs/getting-started`, `/docs/concepts/routing`, `/docs/guides/quickstart-python`,
`/docs/reference`, `/setup`, `/self-host`, `/trust`, `/support`, `/status`,
`/changelog`, `/legal/privacy`, `/legal/terms`, `/signin`, `/signup`.

For every route: **exactly one `h1`**, the `main#main` landmark present, and **no
horizontal overflow** (`scrollWidth <= innerWidth`). Page titles are distinct and
suffixed correctly.

## 4. WebGL, live

| Check          | Result                                                              |
| -------------- | ------------------------------------------------------------------- |
| Context        | **`webgl2`** — a real context, from a real browser                  |
| Canvas         | `719x300`, non-zero                                                 |
| Stage controls | 6 buttons (five stages + the tool-branch toggle)                    |
| Live region    | `Stage 1 of 5: Request`, updating to `Stage 4 of 5: Tools` on click |
| Branch toggle  | `aria-pressed` flips to `true`; the branch is conditional on it     |

## 5. The no-JS and SSR cases, verified from the server HTML

Fetched `/product` with no JavaScript execution at all:

| Check                       | Result                                    |
| --------------------------- | ----------------------------------------- |
| Still plate present         | **yes** (`routing-plate.png` in the HTML) |
| `<canvas>` in the HTML      | **no**                                    |
| Any `three`/scene reference | **no**                                    |

So a reader without JavaScript gets the approved still and the full stage prose, and
three.js is genuinely absent from the initial payload rather than merely deferred.

The docs landing was checked the same way: **all three `data-code-pane` blocks are in
the SSR HTML** with real SDK code (`HeimdallClient`), and the Python pane is the default
— so language switching does not cost a reader without JavaScript their example.

## 6. What this pass did **not** cover (recorded, not claimed)

| Item                                        | Why                                                                                                                                                                                                  |
| ------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Console and admin routes                    | Every one requires an authenticated session; the local gateway has no configured identity provider, so they redirect to sign-in. Verified by unit and HTTP-contract tests instead, not in a browser. |
| Real 200% zoom and reflow                   | No viewport-emulation or zoom control is exposed by the available browser tooling.                                                                                                                   |
| System reduced motion and no-WebGL fallback | The code paths are asserted by the 9 scene tests, but the media-preference and context-loss cases were **not** exercised in a live browser here.                                                     |
| Mobile viewports (320/390/768)              | No device-emulation tool is available; the sweep ran at the browser's own viewport.                                                                                                                  |
| WebGL context loss and restore              | Not exercised live; the listener and message are asserted by test.                                                                                                                                   |
| Field LCP/INP/CLS                           | Needs a deployed origin; Lighthouse here is lab measurement on localhost.                                                                                                                            |
| Screen-reader walkthrough                   | A manual activity with a person.                                                                                                                                                                     |

## 7. Bundle, after the WebGL scene

Measured gzipped: **411.6 KiB** total JS against a 520 KiB budget; the scene chunk is
**132.3 KiB** against 170 KiB; CSS **14.2 KiB** against 30 KiB.
