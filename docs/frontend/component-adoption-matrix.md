# Component adoption matrix (W02)

Date: 2026-09-28. Status: **W02 deliverable**. One row per existing component, plus
the shared UI exports and route consumers, each with a decision and its reason.

## 1. Method

The four requested catalogs were fetched from their **primary** surfaces (not
search summaries) and their license terms read at source. License is checked
**before** any code is copied, because the decisive risk here is redistribution,
not aesthetics.

| Library | Primary surface read | License read at source |
| --- | --- | --- |
| ObsidianUI | `/components`, `/markdown/docs/v-prism.md` (full item source) | item page + registry manifest |
| Componentry | `/` (53 components), `/terms-of-service` | `raw.githubusercontent.com/harshjdhv/componentry/main/LICENSE` |
| Unlumen UI | `/components` (Free/Pro marked) | `unlumen-ui-docs.vercel.app/docs/license` |
| Watermelon UI | `/llms.txt`, `/copyright` | `raw.githubusercontent.com/WatermelonCorp/watermellon-registry/main/LICENSE` |

## 2. License verdicts (the decisive gate)

| Library | License | Adopt into distributed source? |
| --- | --- | --- |
| **Watermelon UI** registry | **MIT** (verified at source) | **Yes**, with the MIT notice retained and per-item Next-compatibility check |
| **Componentry** | **MIT** (verified at source); site terms restrict the *website design and branding*, not the components | **Yes**, per item, retaining the notice; never copy the site's design |
| **ObsidianUI** | Item page states MIT link present but provenance is item-specific; **v-prism loads its geometry and textures from `cdn-new.obsidianui.dev`** | **Adapt only.** A remote-asset dependency cannot enter source control; assets must be replaced with first-party originals before any use |
| **Unlumen UI** | **Restrictive.** "You cannot sell, publish, share, or redistribute the components themselves — individually, in a collection, or through another component registry. This applies to both the original components **and modified versions**." Also bars extracting components for reuse outside a project | **No — rejected.** Heimdall is distributed software; copying these components would be redistribution. Pro items are also paywalled and were **not** purchased |

### Unlumen rejection, stated precisely

Unlumen's terms permit *using* components in a product but prohibit *redistributing*
them, including modified versions and including extracting them for reuse. A
distributed repository is redistribution. Unlumen patterns may inform a first-party
implementation, but **no Unlumen source may be copied into this repository**. This
is recorded as a decision, not an oversight.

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
   required narrative is *request → constraint exclusion → eligible selection →
   optional authorized-tool branch → response*.

**Decision:** build a **bespoke Three.js / React Three Fiber scene with
source-controlled geometry** for W12, using v-prism only as a *lifecycle* reference
(DPR cap, `ResizeObserver`, explicit disposal — patterns, not code).

## 4. Adoption matrix — application components (31)

Decision vocabulary: **Retain** (keep first-party as-is), **Migrate** (keep
first-party, convert styling to Tailwind), **Adapt** (first-party rebuild informed by
a candidate), **Replace** (candidate adopted).

| # | Component | Surface | Current behavior / consumers | Candidate | Decision | Reason |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | `brand` | public | Mark/wordmark rendering; `site-chrome`, auth, console | none needed | **Migrate** | Brand asset, must stay first-party; provenance is recorded in the asset manifest |
| 2 | `site-chrome` | public | Header/footer, no-JS `<details>` nav, theme toggle; all public pages | Watermelon nav blocks (MIT) | **Migrate** | Already accessible and no-JS capable; a registry nav would regress the `<details>` fallback |
| 3 | `navigation-link` | public | Active-route link semantics | none | **Migrate** | Tiny semantic wrapper; nothing to adopt |
| 4 | `theme-toggle` | public | Light/dark/system with persistence | Componentry theme toggles (MIT) | **Retain + Migrate styling** | Persistence and SSR behavior already verified by tests; replacing risks hydration regressions |
| 5 | `home-hero` | public | Hero + `home-hero.module.css` (565 lines) | Componentry `hero-geometric` (MIT) | **Adapt** | Adopt the *composition* idea; keep Heimdall copy, optical palette and the approved still |
| 6 | `home-sections` | public | Landing sections | Watermelon blocks (MIT) | **Migrate** | Factual copy must survive verbatim; registry blocks would import foreign claims |
| 7 | `routing-story` | public | DOM staged narrative, semantic headings | none | **Retain** | This is the accessible prose equivalent the WebGL canvas must not replace |
| 8 | `scroll-sculpture` | public | CSS-transform over approved still; compositor timeline when supported | Componentry `scroll-choreography` (MIT) | **Retain** | It is the still/fallback path and already degrades correctly; W12 adds WebGL alongside, not instead |
| 9 | `auth-shell` | auth | Auth page frame | Unlumen `sidebar-001` — **rejected** | **Migrate** | License prohibits copying; auth chrome must not depend on a foreign component |
| 10 | `auth-forms` | auth | Return-destination safety, CSRF, validation | none | **Retain** | Security-bearing; no decorative library may touch it |
| 11 | `docs-shell` | docs | Sidebar/nav/article frame, private-doc exclusion | Watermelon blocks (MIT); Unlumen `sidebar-001` **rejected** | **Adapt** | Build first-party navigation informed by the pattern; keep the private-doc rule |
| 12 | `docs-search` | docs | Client search over public-only index | none | **Retain** | Index is built from the FE014 pipeline; a registry search would break the private exclusion |
| 13 | `markdown-content` | docs | Safe rendering of authored Markdown | none | **Retain** | Rendering safety is a tested boundary |
| 14 | `code-block` | docs | Preformatted code, language label | ObsidianUI text effects (adapt-only) | **Migrate** | Static render; keep first-party for provenance |
| 15 | `code-tabs` | docs | Language tabs (currently present, single-language content) | Unlumen `motion-tabs-menu` — **rejected** | **Adapt → W08** | W08 rebuilds this as the real language switcher; license rules out the candidate |
| 16 | `copy-button` | docs | Copy with accessible feedback | none | **Migrate** | Copy semantics already correct; keep |
| 17 | `console-shell` | console | Tenant-aware console frame | none | **Migrate** | Tenant/operator boundaries must not depend on a foreign component |
| 18 | `console-navigation` | console | Console nav | Unlumen `sidebar-001` — **rejected** | **Migrate** | License |
| 19 | `console-recovery` | console | Error/permission recovery states | none | **Migrate** | Permission semantics |
| 20 | `action-form` | console | Server-action form wrapper, pending/error/secret reveal | none | **Retain** | Security-bearing (one-time secret, CSRF) |
| 21 | `operator-form` | admin | Operator action wrapper | none | **Retain** | Operator authority boundary |
| 22 | `policy-rule-editor` | console | Policy JSON editing + diff | none | **Migrate** | Narrowing-only rule lives server-side; editor is a thin surface |
| 23 | `route-preview-form` | console | Dry-run preview + snippet + eliminations | none | **Migrate** | Contract-bearing |
| 24 | `playground-form` | console | Live JSON invocation | none | **Retain** | Live-budget semantics |
| 25 | `playground-stream` | console | SSE stream + real abort | none | **Retain** | Abort/terminal-frame semantics are tested; do not disturb |
| 26 | `request-fields` | console | Request metadata fields | none | **Migrate** | Metadata-only rule |
| 27 | `request-export` | console | Redacted export | none | **Retain** | Redaction boundary |
| 28 | `request-setup-status` | console | Readiness/onboarding status | none | **Migrate** | Honesty semantics |
| 29 | `status-label` | console | Status tone mapping | Watermelon badges (MIT) | **Migrate** | Tone mapping is a semantic decision already tested |
| 30 | `download-file` | console | Diagnostic bundle download | none | **Retain** | Never-uploaded rule |
| 31 | `page-recovery` | system | Global error/not-found recovery | none | **Migrate** | Framework boundary |

## 5. Adoption matrix — shared UI exports (16)

| # | Export | Decision | Reason |
| --- | --- | --- | --- |
| 1 | `Button` | **Migrate** | Native `<button>` semantics + variants; a registry button would add deps for no behavior |
| 2 | `LinkButton` | **Migrate** | Anchor semantics must stay |
| 3 | `Spinner` | **Migrate** | Trivial; keeps bundle small |
| 4 | `StatusBadge` | **Migrate** | Tone mapping is a product decision |
| 5 | `Skeleton` | **Migrate** | Trivial |
| 6 | `UnknownValue` | **Retain** | Encodes the "unknown is not zero" rule; not decorative |
| 7 | `Field` | **Migrate** | Label/description/error wiring |
| 8 | `Input` | **Migrate** | Native validation + required semantics |
| 9 | `Textarea` | **Migrate** | Same |
| 10 | `Select` | **Migrate** | Native select; keeps keyboard/AT behavior |
| 11 | `Switch` | **Retain** | Checkbox-based semantics; Unlumen's `apple-switch` is **rejected** (license) and would be less accessible |
| 12 | `Dialog` | **Retain** | Focus trap, inert, return focus — already tested; a registry dialog is a regression risk |
| 13 | `Tabs` | **Adapt → W08** | Keyboard tab semantics retained; W08 adds real language switching |
| 14 | `DataTable` | **Retain** | Caption/scope semantics asserted by the a11y suite |
| 15 | `Pagination` | **Retain** | Cursor/accessible naming already correct |
| 16 | `CodeBlock` | **Migrate** | Keep first-party; syntax highlighting is W08's concern |

## 6. Route consumers (39 pages)

Every page consumes the shell for its surface plus shared UI. The migration order
follows the plan's bottom-up rule:

| Surface | Pages | Shell | Migration block |
| --- | --- | --- | --- |
| Public/marketing | `/`, `/product`, `/models`, `/self-host`, `/setup`, `/support`, `/status`, `/changelog`, `/trust`, `/legal/[doc]`, `/signin`, `/signup` | `site-chrome`, `auth-shell` | **W14** |
| Docs | `/docs`, `/docs/[...slug]`, `/docs/reference` | `docs-shell` | **W09/W10** |
| Console | `/console` + 13 sub-routes | `console-shell` | **W15** |
| Admin | `/admin` + 4 sub-routes | admin layout | **W15** |
| API | `/api/diagnostics` | none | not styled |

Counts were verified at W01 (39 page files).

## 7. What W02 did not do

- **No dependency installed**, no registry payload fetched into the repo, no code
  copied. W04 owns installation.
- **No Pro purchase.** Unlumen Pro items were not accessed.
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
3. **W08** — build `CodeTabs` first-party; Unlumen's tabs are license-blocked.
4. **W11** — evaluate bespoke R3F 9 against the storyboard; v-prism rejected as-is.
5. **W12** — source-controlled geometry only; no remote asset fetch at runtime.
6. **W14** — public surfaces may adapt MIT Componentry/Watermelon *compositions*;
   copy stays Heimdall's and factual claims are not imported.
