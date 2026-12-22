# Component adoption matrix (W02)

Date: 2026-09-28. Status: **W02 deliverable**. One row per existing component, plus
the shared UI exports and route consumers, each with a decision and its reason.

## 1. Method

The four requested catalogs were fetched from their **primary** surfaces (not
search summaries) and their license terms read at source. License is checked
**before** any code is copied, because the decisive risk here is redistribution,
not aesthetics.

| Library       | Primary surface read                                          | License read at source                                                       |
| ------------- | ------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| ObsidianUI    | `/components`, `/markdown/docs/v-prism.md` (full item source) | item page + registry manifest                                                |
| Componentry   | `/` (53 components), `/terms-of-service`                      | `raw.githubusercontent.com/harshjdhv/componentry/main/LICENSE`               |
| Unlumen UI    | `/components` (Free/Pro marked)                               | `unlumen-ui-docs.vercel.app/docs/license`                                    |
| Watermelon UI | `/llms.txt`, `/copyright`                                     | `raw.githubusercontent.com/WatermelonCorp/watermellon-registry/main/LICENSE` |

## 2. License verdicts (the decisive gate)

| Library                    | License                                                                                                                                                                                                                                                                                                                                                                                                            | Adopt into distributed source?                                                                                                                                                                                                                                                                                                                                                            |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Watermelon UI** registry | **MIT** (verified at source)                                                                                                                                                                                                                                                                                                                                                                                       | **Yes**, with the MIT notice retained and per-item Next-compatibility check                                                                                                                                                                                                                                                                                                               |
| **Componentry**            | **MIT** (verified at source); site terms restrict the _website design and branding_, not the components                                                                                                                                                                                                                                                                                                            | **Yes**, per item, retaining the notice; never copy the site's design                                                                                                                                                                                                                                                                                                                     |
| **ObsidianUI**             | Item page states MIT link present but provenance is item-specific; **v-prism loads its geometry and textures from `cdn-new.obsidianui.dev`**                                                                                                                                                                                                                                                                       | **Adapt only.** A remote-asset dependency cannot enter source control; assets must be replaced with first-party originals before any use                                                                                                                                                                                                                                                  |
| **Unlumen UI**             | Restricts _redistributing the components_ ("individually, in a collection, or through another component registry"), including modified versions, and bars extracting them for reuse outside the project. It explicitly **permits using them in a product**: "You can use and modify Unlumen UI components in personal projects, commercial products, and paid client work." Free components require no attribution | **Adoptable with a condition.** Per the founder's clarification that **Heimdall is not redistributed**, using and modifying the free components inside this application is permitted. The condition: if the repository is ever published or the components are ever extracted for reuse elsewhere, this decision must be revisited. Pro items remain paywalled and were **not** purchased |

### Unlumen position, stated precisely (corrected 2026-09-28)

The earlier assessment in this file called Unlumen **rejected** on the grounds that a
distributed repository is redistribution. **That was over-strict and is corrected
here.** The founder clarified that **Heimdall is not redistributed**: it is not
published as source, not sold, and not offered as a component library or registry.
Unlumen's terms therefore permit using and modifying its free components in this
application, which is the use case the licence describes as allowed.

What remains true and must be honoured:

- The components may not be **re-published** as a library, registry or kit, and may
  not be extracted for reuse outside this project. If the repository is ever made
  public, or the licence decision (FO-06) is taken in favour of distribution, this
  decision must be revisited **before** that happens.
- Copyright notices and licence terms must be retained with any copied source.
- **Pro items are paywalled and were not purchased**, so they remain unavailable
  regardless of this correction.
- The technical findings are unaffected: the components still need per-item
  dependency, accessibility and Next-fit review before adoption.

## 3. The decisive finding for the WebGL scene (W11/W12)

`v-prism` is the only shortlisted item that renders real Three.js. It is **not
adoptable as the Heimdall scene**, for three independent reasons:

1. **Remote assets.** `TextureLoader` fetches four textures and `GLTFLoader` fetches
   `prism.glb` from `https://cdn-new.obsidianui.dev/...`. The item page itself says
   "Replace these URLs with your own assets for offline use." Source-controlled
   geometry is required by the master prompt.
2. **Provenance.** The source comment states it is "Recreated from Vercel's v-prism"
   with named third-party shader authors (Zucconi, JuliaPoo). The master prompt
   forbids copying another product's scene.
3. **It does not implement the story.** It is a glass prism bending a beam. Heimdall's
   required narrative is _request → constraint exclusion → eligible selection →
   optional authorized-tool branch → response_.

**Decision:** build a **bespoke Three.js / React Three Fiber scene with
source-controlled geometry** for W12, using v-prism only as a _lifecycle_ reference
(DPR cap, `ResizeObserver`, explicit disposal — patterns, not code).

## 4. Adoption matrix — application components (31)

Decision vocabulary: **Retain** (keep first-party as-is), **Migrate** (keep
first-party, convert styling to Tailwind), **Adapt** (first-party rebuild informed by
a candidate), **Replace** (candidate adopted).

| #   | Component              | Surface | Current behavior / consumers                                          | Candidate                                             | Decision                     | Reason                                                                                              |
| --- | ---------------------- | ------- | --------------------------------------------------------------------- | ----------------------------------------------------- | ---------------------------- | --------------------------------------------------------------------------------------------------- |
| 1   | `brand`                | public  | Mark/wordmark rendering; `site-chrome`, auth, console                 | none needed                                           | **Migrate**                  | Brand asset, must stay first-party; provenance is recorded in the asset manifest                    |
| 2   | `site-chrome`          | public  | Header/footer, no-JS `<details>` nav, theme toggle; all public pages  | Watermelon nav blocks (MIT)                           | **Migrate**                  | Already accessible and no-JS capable; a registry nav would regress the `<details>` fallback         |
| 3   | `navigation-link`      | public  | Active-route link semantics                                           | none                                                  | **Migrate**                  | Tiny semantic wrapper; nothing to adopt                                                             |
| 4   | `theme-toggle`         | public  | Light/dark/system with persistence                                    | Componentry theme toggles (MIT)                       | **Retain + Migrate styling** | Persistence and SSR behavior already verified by tests; replacing risks hydration regressions       |
| 5   | `home-hero`            | public  | Hero + `home-hero.module.css` (565 lines)                             | Componentry `hero-geometric` (MIT)                    | **Adapt**                    | Adopt the _composition_ idea; keep Heimdall copy, optical palette and the approved still            |
| 6   | `home-sections`        | public  | Landing sections                                                      | Watermelon blocks (MIT)                               | **Migrate**                  | Factual copy must survive verbatim; registry blocks would import foreign claims                     |
| 7   | `routing-story`        | public  | DOM staged narrative, semantic headings                               | none                                                  | **Retain**                   | This is the accessible prose equivalent the WebGL canvas must not replace                           |
| 8   | `scroll-sculpture`     | public  | CSS-transform over approved still; compositor timeline when supported | Componentry `scroll-choreography` (MIT)               | **Retain**                   | It is the still/fallback path and already degrades correctly; W12 adds WebGL alongside, not instead |
| 9   | `auth-shell`           | auth    | Auth page frame                                                       | Unlumen `sidebar-001` (free)                          | **Migrate**                  | License prohibits copying; auth chrome must not depend on a foreign component                       |
| 10  | `auth-forms`           | auth    | Return-destination safety, CSRF, validation                           | none                                                  | **Retain**                   | Security-bearing; no decorative library may touch it                                                |
| 11  | `docs-shell`           | docs    | Sidebar/nav/article frame, private-doc exclusion                      | Watermelon blocks (MIT); Unlumen `sidebar-001` (free) | **Adapt**                    | Build first-party navigation informed by the pattern; keep the private-doc rule                     |
| 12  | `docs-search`          | docs    | Client search over public-only index                                  | none                                                  | **Retain**                   | Index is built from the FE014 pipeline; a registry search would break the private exclusion         |
| 13  | `markdown-content`     | docs    | Safe rendering of authored Markdown                                   | none                                                  | **Retain**                   | Rendering safety is a tested boundary                                                               |
| 14  | `code-block`           | docs    | Preformatted code, language label                                     | ObsidianUI text effects (adapt-only)                  | **Migrate**                  | Static render; keep first-party for provenance                                                      |
| 15  | `code-tabs`            | docs    | Language tabs (currently present, single-language content)            | Unlumen `motion-tabs-menu` (Pro, not purchased)       | **Adapt → W08**              | W08 rebuilds this as the real language switcher; license rules out the candidate                    |
| 16  | `copy-button`          | docs    | Copy with accessible feedback                                         | none                                                  | **Migrate**                  | Copy semantics already correct; keep                                                                |
| 17  | `console-shell`        | console | Tenant-aware console frame                                            | none                                                  | **Migrate**                  | Tenant/operator boundaries must not depend on a foreign component                                   |
| 18  | `console-navigation`   | console | Console nav                                                           | Unlumen `sidebar-001` (free)                          | **Migrate**                  | License                                                                                             |
| 19  | `console-recovery`     | console | Error/permission recovery states                                      | none                                                  | **Migrate**                  | Permission semantics                                                                                |
| 20  | `action-form`          | console | Server-action form wrapper, pending/error/secret reveal               | none                                                  | **Retain**                   | Security-bearing (one-time secret, CSRF)                                                            |
| 21  | `operator-form`        | admin   | Operator action wrapper                                               | none                                                  | **Retain**                   | Operator authority boundary                                                                         |
| 22  | `policy-rule-editor`   | console | Policy JSON editing + diff                                            | none                                                  | **Migrate**                  | Narrowing-only rule lives server-side; editor is a thin surface                                     |
| 23  | `route-preview-form`   | console | Dry-run preview + snippet + eliminations                              | none                                                  | **Migrate**                  | Contract-bearing                                                                                    |
| 24  | `playground-form`      | console | Live JSON invocation                                                  | none                                                  | **Retain**                   | Live-budget semantics                                                                               |
| 25  | `playground-stream`    | console | SSE stream + real abort                                               | none                                                  | **Retain**                   | Abort/terminal-frame semantics are tested; do not disturb                                           |
| 26  | `request-fields`       | console | Request metadata fields                                               | none                                                  | **Migrate**                  | Metadata-only rule                                                                                  |
| 27  | `request-export`       | console | Redacted export                                                       | none                                                  | **Retain**                   | Redaction boundary                                                                                  |
| 28  | `request-setup-status` | console | Readiness/onboarding status                                           | none                                                  | **Migrate**                  | Honesty semantics                                                                                   |
| 29  | `status-label`         | console | Status tone mapping                                                   | Watermelon badges (MIT)                               | **Migrate**                  | Tone mapping is a semantic decision already tested                                                  |
| 30  | `download-file`        | console | Diagnostic bundle download                                            | none                                                  | **Retain**                   | Never-uploaded rule                                                                                 |
| 31  | `page-recovery`        | system  | Global error/not-found recovery                                       | none                                                  | **Migrate**                  | Framework boundary                                                                                  |

## 5. Adoption matrix — shared UI exports (16)

| #   | Export         | Decision        | Reason                                                                                                                                                                                                          |
| --- | -------------- | --------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | `Button`       | **Migrate**     | Native `<button>` semantics + variants; a registry button would add deps for no behavior                                                                                                                        |
| 2   | `LinkButton`   | **Migrate**     | Anchor semantics must stay                                                                                                                                                                                      |
| 3   | `Spinner`      | **Migrate**     | Trivial; keeps bundle small                                                                                                                                                                                     |
| 4   | `StatusBadge`  | **Migrate**     | Tone mapping is a product decision                                                                                                                                                                              |
| 5   | `Skeleton`     | **Migrate**     | Trivial                                                                                                                                                                                                         |
| 6   | `UnknownValue` | **Retain**      | Encodes the "unknown is not zero" rule; not decorative                                                                                                                                                          |
| 7   | `Field`        | **Migrate**     | Label/description/error wiring                                                                                                                                                                                  |
| 8   | `Input`        | **Migrate**     | Native validation + required semantics                                                                                                                                                                          |
| 9   | `Textarea`     | **Migrate**     | Same                                                                                                                                                                                                            |
| 10  | `Select`       | **Migrate**     | Native select; keeps keyboard/AT behavior                                                                                                                                                                       |
| 11  | `Switch`       | **Retain**      | Checkbox-based semantics. Unlumen's `apple-switch` (free) is available under the corrected licence position, but a checkbox-based switch is more accessible than a styled div, so the first-party control stays |
| 12  | `Dialog`       | **Retain**      | Focus trap, inert, return focus — already tested; a registry dialog is a regression risk                                                                                                                        |
| 13  | `Tabs`         | **Adapt → W08** | Keyboard tab semantics retained; W08 adds real language switching                                                                                                                                               |
| 14  | `DataTable`    | **Retain**      | Caption/scope semantics asserted by the a11y suite                                                                                                                                                              |
| 15  | `Pagination`   | **Retain**      | Cursor/accessible naming already correct                                                                                                                                                                        |
| 16  | `CodeBlock`    | **Migrate**     | Keep first-party; syntax highlighting is W08's concern                                                                                                                                                          |

## 6. Route consumers (39 pages)

Every page consumes the shell for its surface plus shared UI. The migration order
follows the plan's bottom-up rule:

| Surface          | Pages                                                                                                                                   | Shell                       | Migration block |
| ---------------- | --------------------------------------------------------------------------------------------------------------------------------------- | --------------------------- | --------------- |
| Public/marketing | `/`, `/product`, `/models`, `/self-host`, `/setup`, `/support`, `/status`, `/changelog`, `/trust`, `/legal/[doc]`, `/signin`, `/signup` | `site-chrome`, `auth-shell` | **W14**         |
| Docs             | `/docs`, `/docs/[...slug]`, `/docs/reference`                                                                                           | `docs-shell`                | **W09/W10**     |
| Console          | `/console` + 13 sub-routes                                                                                                              | `console-shell`             | **W15**         |
| Admin            | `/admin` + 4 sub-routes                                                                                                                 | admin layout                | **W15**         |
| API              | `/api/diagnostics`                                                                                                                      | none                        | not styled      |

Counts were verified at W01 (39 page files).

## 7. What W02 did not do

- **No dependency installed**, no registry payload fetched into the repo, no code
  copied. W04 owns installation.
- **No Pro purchase.** Unlumen Pro items were not accessed. Free items are usable per the corrected position above.
- **No prototype run in isolation** — recorded honestly: the isolated-prototype step
  is deferred to W11, where a real WebGL spike decides the scene, and to W04/W05,
  where a single component is prototyped before the shared migration begins.
- **No claim** that any candidate passes the gates; each adopt/adapt decision above
  is conditional on the per-item dependency and accessibility check at its owning
  block.

## 8. Decisions recorded for later blocks

1. **W04** — install Tailwind + `@tailwindcss/postcss` pinned to Next 16/React 19.
2. **W05** — migrate shared UI first; no third-party component replaces a working
   accessible primitive.
3. **W08** — build `CodeTabs` first-party; the Unlumen tabs candidate is Pro and was not purchased, so it is not an option for this work.
4. **W11** — evaluate bespoke R3F 9 against the storyboard; v-prism rejected as-is.
5. **W12** — source-controlled geometry only; no remote asset fetch at runtime.
6. **W14** — public surfaces may adapt MIT Componentry/Watermelon _compositions_;
   copy stays Heimdall's and factual claims are not imported.

## 9. Outcome: what was actually adopted

Added 2026-09-28 at the end of W16, because the matrix above is the W02 audit and its
rows describe the state at that time. This is what the audit was _used for_.

**No third-party component was adopted.** Three libraries were judged adoptable per item
(Watermelon MIT, Componentry MIT, Unlumen free items) and one adapt-only (ObsidianUI), and
none of them ended up in the application. Every case resolved first-party, because the
accessible primitive already existed and worked — a hero, a disclosure, a tabs strip, a
table, a form field — and W02's own condition was that a third-party component is adopted
only where it adds value the first-party one does not. Replacing a working accessible
primitive with a foreign one would have been churn with licence surface attached.

The audit still earned its place: it is what established that **ObsidianUI's `v-prism` was
disqualified on technical grounds** (it fetches geometry and four textures from a remote
CDN at runtime, and recreates Vercel's scene rather than providing a routing mechanism),
and that the libraries could be _used and modified_ at all, given that Heimdall is not
redistributed. Both of those shaped the scene work in W11–W13.

**One dependency was added**, and it is a rendering library rather than a component
library: **`three` 0.186.1**, for the WebGL scene, because the brief required real WebGL.
It was chosen over react-three-fiber on a measurement — R3F produced an 899 KB chunk
(237 KiB gzipped) against 534.8 KB (132 KiB gzipped) for the same scene on `three`
directly, so R3F was uninstalled. The full comparison is in §3.

**The migration itself added no component dependency.** Tailwind and its PostCSS plugin
are build tooling; the theme bridge and the component classes in `@layer components` are
first-party. The workspace's runtime dependencies remain: `next`, `react`, `react-dom`,
`three` and the internal `@heimdall/*` packages on the web side.

**Two rows above are now historical, and deliberately left as written.** §4 row 5
describes `home-hero` as "Hero + `home-hero.module.css` (565 lines)" — that module was
deleted in W14 and the composition now lives on utilities against named `--r-*` plate
variables; the conversion and its verification are in
`webgl-w14-hero-conversion-evidence.md`. §4 row 6's `home-sections` decision (**Migrate**)
was carried out in W14, and §5's shared-export rows were carried out in W05. The rows are
not rewritten because an audit whose decisions have been quietly edited to match the
outcome stops being evidence that the decisions were made.
