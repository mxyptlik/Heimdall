# W01 — Baseline record

Date: 2026-09-28. Status: **DONE**. This is the W01 deliverable: the state of the
repository before any WebGL/Tailwind/component work begins, so that later claims
can be compared against a recorded starting point.

## 1. Git state (not modified by this workstream)

| Fact                      | Value                                                         |
| ------------------------- | ------------------------------------------------------------- |
| Branch                    | `master`                                                      |
| HEAD                      | `49baf03 document T047/T052 pilot environment variable names` |
| Changed/untracked entries | **251**                                                       |
| Full listing              | [w01-git-status.txt](evidence/w01-git-status.txt)             |
| HEAD record               | [w01-head.txt](evidence/w01-head.txt)                         |

The tree is dirty and much of `apps/web` is untracked relative to HEAD. **No reset,
clean, mass-format or deletion was performed.** No commit, push or deploy.

## 2. Source hash snapshot

107 source files hashed (web TSX/TS/CSS, shared UI, docs package, `package.json`,
`next.config.mjs`):

[w01-source-hashes.txt](evidence/w01-source-hashes.txt)

This is the comparison baseline: a file whose hash changes during the migration is
a file this workstream touched.

## 3. Inventory (recounted from source, not from task prose)

| Surface                                         | Count  | Agreement with the plan |
| ----------------------------------------------- | ------ | ----------------------- |
| Page files (`page.tsx`)                         | **39** | matches                 |
| Application components (`src/components/*.tsx`) | **31** | matches                 |
| Shared UI exports (`packages/ui`)               | **16** | matches                 |

The 31 components, verified against the plan's list:

- **Public/brand/motion (8):** `brand`, `site-chrome`, `navigation-link`, `theme-toggle`, `home-hero`, `home-sections`, `routing-story`, `scroll-sculpture`
- **Auth (2):** `auth-shell`, `auth-forms`
- **Docs (6):** `docs-shell`, `docs-search`, `markdown-content`, `code-block`, `code-tabs`, `copy-button`
- **Console/admin (14):** `console-shell`, `console-navigation`, `console-recovery`, `action-form`, `operator-form`, `policy-rule-editor`, `route-preview-form`, `playground-form`, `playground-stream`, `request-fields`, `request-export`, `request-setup-status`, `status-label`, `download-file`
- **System (1):** `page-recovery`

The 16 shared UI exports: `Button`, `CodeBlock`, `DataTable`, `Dialog`, `Field`,
`Input`, `LinkButton`, `Pagination`, `Select`, `Skeleton`, `Spinner`,
`StatusBadge`, `Switch`, `Tabs`, `Textarea`, `UnknownValue`.

## 4. CSS state (recounted; the plan's estimates are close)

| File                                           | Lines (plan estimate) |
| ---------------------------------------------- | --------------------- |
| `apps/web/src/app/globals.css`                 | **1681** (≈1670)      |
| `apps/web/src/components/home-hero.module.css` | **565** (≈561)        |
| `apps/web/src/app/console/console.css`         | **465** (≈462)        |
| `apps/web/src/styles/tokens.css`               | **117** (117)         |

Tailwind is **absent**: `apps/web/package.json` dependencies are
`@heimdall/console-client`, `@heimdall/console-contracts`, `@heimdall/docs`,
`@heimdall/ui`, `next`, `react`, `react-dom`. No Tailwind or PostCSS integration.

## 5. Stack versions

| Package           | Version |
| ----------------- | ------- |
| Next              | 16.3.6  |
| React / React DOM | 19.3.0  |

Per the plan, Tailwind must be pinned compatible with these and R3F 9 is the
React 19 line.

## 6. Existing graphics components (important for W11/W12)

Two existing components were inspected rather than assumed:

- **`scroll-sculpture`** — a client-side **progressive enhancement over the approved
  still image**: it applies a CSS `transform` driven by scroll position, and defers
  to the compositor timeline when `animation-timeline: scroll()` is supported. It is
  **not** WebGL and **not** a canvas. It is the still/fallback path.
- **`routing-story`** — a **DOM** staged narrative (Request → Constraints → Selection
  → …) with semantic headings, body text and an "evidence" line per stage. It is the
  adjacent prose the WebGL scene must not duplicate or replace.

**Consequence for W12:** the required scene must be a genuinely new, real-WebGL
component. Neither existing component satisfies the master prompt's "no CSS/SVG
impersonation" rule, and the still plate remains the fallback rather than being
deleted.

## 7. Verification baseline (before this workstream)

| Check                | Result                                      |
| -------------------- | ------------------------------------------- |
| Gateway suite        | 99 files, **850 tests passed / 0 failures** |
| Web suite            | 11 files, **63 tests passed**               |
| Docs suite           | 14 tests passed                             |
| `tsc -b`             | clean                                       |
| `pnpm lint`          | clean                                       |
| Boundaries           | 207 source files                            |
| `docs:check`         | 12 pages up to date                         |
| Web production build | green                                       |
| Bundle budget        | within budget (618.2 KiB JS / 900 budget)   |

These are the numbers later W-block claims must be compared against.

## 8. Unfinished prior investigation (preserved, not silently dropped)

While working the earlier outstanding-work register I was mid-investigation on review
finding **F01 / probe R05**: `certifiedQuality` in
`selection/domain/ranking.ts` returns `true` when `baselineQuality` is undefined, so
in the current build (synthetic catalog, no evaluation data) the quality-regression
floor is **not enforced**. The interface and the with-baseline comparison now exist
and are tested (`ranking.test.ts` uses `baselineQuality: '0.95'`), but the no-baseline
path fails **open** while the module comment claims sparse evidence never masquerades
as proven quality.

That investigation is **paused, not resolved**, and is recorded here so it is not
lost. It is a routing-safety question, not part of W01–W19, and it must not be
mistaken for closed.

## 9. What W01 did not do

- No dependency installed, no file migrated, no CSS removed.
- No external catalog fetched (that is W02).
- No scene written (W11/W12).
- No claim about any W02–W19 acceptance criterion.
