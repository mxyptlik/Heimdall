---
name: Heimdall
description: Precision optical bench for clear, policy-aware model routing.
colors:
  accent: '#ad3d18'
  brand-orange: '#ed652f'
  brand-violet: '#7460a8'
  canvas: '#f6f4f0'
  surface: '#fffdfa'
  surface-raised: '#ffffff'
  surface-sunken: '#ece8e1'
  ink: '#292724'
  muted: '#66615b'
  border: '#d6cfc5'
  text-on-accent: '#ffffff'
  focus-ring: '#6c459b'
  hero-ground-start: '#faf6f1'
  hero-ground-end: '#f4f0ea'
  hero-support: '#544761'
  status-neutral-fg: '#56504a'
  status-neutral-bg: '#ece8e1'
  status-positive-fg: '#594080'
  status-positive-bg: '#eee7f8'
  status-caution-fg: '#75430f'
  status-caution-bg: '#f8ecd5'
  status-danger-fg: '#972c30'
  status-danger-bg: '#f9e4e3'
  dark-canvas: '#1c1917'
  dark-surface: '#24211e'
  dark-surface-raised: '#2e2925'
  dark-surface-sunken: '#151311'
  dark-ink: '#f5efe7'
  dark-muted: '#bfb4a8'
  dark-accent: '#ffa879'
  dark-border: '#4c433b'
  dark-text-on-accent: '#281b12'
  dark-focus-ring: '#cbb3ed'
  dark-hero-ground-start: '#27221f'
  dark-hero-ground-end: '#1c1917'
  dark-hero-support: '#d5c7e5'
  dark-status-neutral-fg: '#d9cdc0'
  dark-status-neutral-bg: '#37302b'
  dark-status-positive-fg: '#d3bcef'
  dark-status-positive-bg: '#362643'
  dark-status-caution-fg: '#f5cd90'
  dark-status-caution-bg: '#423014'
  dark-status-danger-fg: '#ffc0b7'
  dark-status-danger-bg: '#462724'
typography:
  hero-display:
    fontFamily: 'var(--font-display-local), serif'
    fontSize: '7.4cqw'
    fontWeight: 600
    lineHeight: 0.91
    letterSpacing: '-0.035em'
  hero-continuation:
    fontFamily: 'var(--font-display-local), serif'
    fontSize: '4.4cqw'
    fontWeight: 600
    lineHeight: 1.1
    letterSpacing: '-0.035em'
  public-display:
    fontFamily: 'var(--font-display-local), Georgia, serif'
    fontSize: 'clamp(3rem, 6vw, 6rem)'
    fontWeight: 400
    lineHeight: 1.2
    letterSpacing: '-0.035em'
  public-headline:
    fontFamily: 'var(--font-display-local), Georgia, serif'
    fontSize: 'clamp(2.5rem, 4.5vw, 4.5rem)'
    fontWeight: 400
    lineHeight: 1.2
    letterSpacing: '-0.035em'
  docs-title:
    fontFamily: "var(--font-body-local), 'Segoe UI', sans-serif"
    fontSize: '2.4rem'
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: '-0.035em'
  console-title:
    fontFamily: "var(--font-body-local), 'Segoe UI', sans-serif"
    fontSize: '2rem'
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: '-0.03em'
  body:
    fontFamily: "var(--font-body-local), 'Segoe UI', sans-serif"
    fontSize: '1rem'
    fontWeight: 400
    lineHeight: 1.7
  docs-body:
    fontFamily: "var(--font-body-local), 'Segoe UI', sans-serif"
    fontSize: '1rem'
    lineHeight: 1.85
  label:
    fontFamily: "var(--font-body-local), 'Segoe UI', sans-serif"
    fontSize: '0.875rem'
    fontWeight: 600
    lineHeight: 1.7
  status-label:
    fontFamily: "var(--font-body-local), 'Segoe UI', sans-serif"
    fontSize: '0.75rem'
    fontWeight: 600
    lineHeight: 1.7
  code:
    fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'
    fontSize: '0.8125rem'
    lineHeight: 1.8
rounded:
  sm: '6px'
  md: '8px'
  lg: '14px'
  pill: '999px'
  hero-control: '5px'
spacing:
  space-1: '4px'
  space-2: '8px'
  space-3: '12px'
  space-4: '16px'
  space-5: '24px'
  space-6: '32px'
  space-7: '48px'
  space-8: '64px'
  space-9: '96px'
components:
  button-public-primary:
    backgroundColor: '{colors.accent}'
    textColor: '{colors.text-on-accent}'
    rounded: '{rounded.md}'
    padding: '12px 20px'
  button-public-secondary:
    backgroundColor: 'transparent'
    textColor: '{colors.accent}'
    rounded: '{rounded.md}'
    padding: '12px 20px'
  button-ui-primary:
    backgroundColor: '{colors.accent}'
    textColor: '{colors.text-on-accent}'
    rounded: '{rounded.md}'
    padding: '8px 16px'
  button-ui-secondary:
    backgroundColor: 'transparent'
    textColor: '{colors.accent}'
    rounded: '{rounded.md}'
    padding: '8px 16px'
  button-ui-danger:
    backgroundColor: '{colors.status-danger-bg}'
    textColor: '{colors.status-danger-fg}'
    rounded: '{rounded.md}'
    padding: '8px 16px'
  field:
    backgroundColor: '{colors.surface}'
    textColor: '{colors.ink}'
    rounded: '{rounded.sm}'
    padding: '10px 12px'
  search-field:
    backgroundColor: '{colors.surface}'
    textColor: '{colors.ink}'
    rounded: '{rounded.sm}'
    padding: '12px 16px'
  status-neutral:
    backgroundColor: '{colors.status-neutral-bg}'
    textColor: '{colors.status-neutral-fg}'
    typography: '{typography.status-label}'
    rounded: '{rounded.pill}'
    padding: '2px 8px'
  status-positive:
    backgroundColor: '{colors.status-positive-bg}'
    textColor: '{colors.status-positive-fg}'
    typography: '{typography.status-label}'
    rounded: '{rounded.pill}'
    padding: '2px 8px'
  status-caution:
    backgroundColor: '{colors.status-caution-bg}'
    textColor: '{colors.status-caution-fg}'
    typography: '{typography.status-label}'
    rounded: '{rounded.pill}'
    padding: '2px 8px'
  status-danger:
    backgroundColor: '{colors.status-danger-bg}'
    textColor: '{colors.status-danger-fg}'
    typography: '{typography.status-label}'
    rounded: '{rounded.pill}'
    padding: '2px 8px'
  editorial-container:
    backgroundColor: 'transparent'
    padding: '28px 0'
  console-navigation-item:
    textColor: '{colors.muted}'
    rounded: '{rounded.sm}'
    padding: '10px 12px'
  console-navigation-current:
    backgroundColor: '{colors.surface}'
    textColor: '{colors.accent}'
    rounded: '{rounded.sm}'
    padding: '10px 12px'
---

# Design System: Heimdall

## Overview

**Creative North Star: "Precision optical bench"**

Warm stone, paper, charcoal and ceramic violet give model selection a physical, understandable setting. One orange trajectory crosses an optical filtering bench. Expressive serif headings create the public voice; open sections, fine rules and quieter sans-serif controls keep the explanation readable.

The same world supports three densities: spacious public persuasion, bounded documentation reading, and compact console/admin operation. The sculpture and geometric trace belong to the public explanation. Documentation and task interfaces inherit the palette, typography and precise feedback without becoming theatrical instruments. The founder-approved centered panoramic composition is one expression of this world, not a mandatory layout for every screen.

The incumbent token system was extracted after the first finish-review fix batch. The 2026-09-27 refinement merges implemented layout, component and motion changes without replacing that system. The 2026-09-28 migration moved the styling onto **Tailwind CSS v4**: `src/styles/tailwind-theme.css` bridges the semantic tokens into utilities through `@theme inline`, so a single utility resolves to `var(--token)` and adapts across light, explicit dark and system dark with no `dark:` duplication. The retired landing hero's CSS module is gone; its plate percentages survive as named `--r-*` theme variables.

Sources: `src/styles/tokens.css`, `src/styles/tailwind-theme.css`, `src/app/globals.css`, `src/app/console/console.css`, `src/components/home-hero.tsx`, `src/components/routing-story.tsx` and `../../packages/ui/src`. Master semantic tokens remain `../../design/tokens/heimdall.css`; delivery copies carry their checksum. Frontmatter remains the incumbent normative token record.

The layer order is load-bearing and is declared at the top of `globals.css`: `theme, base, legacy, components, utilities`. **Unlayered CSS outranks layered CSS regardless of specificity**, so the legacy sheet sits deliberately _below_ the utilities; before that was corrected, a stray unlayered rule silently defeated every utility. What remains in the legacy sheet is content typography and element defaults that nothing has replaced yet. What remains outside it is deliberate: the `--r-*` plate coordinates, two WebGL/keyframe animations, and the shared component classes in `@layer components`. Documentation of source behavior does not establish runtime or release acceptance.

**Key Characteristics:**

- Warm studio ground and clear charcoal text.
- Playfair Display expression with Biryani reading and controls.
- One illustrative optical bench and exact geometric routing linework.
- Open ruled sections, tonal task surfaces and restrained control corners.
- Native scrolling with visible still and reduced-motion alternatives.

## Colors

Warm neutrals carry content; orange marks action or trajectory, while violet marks the optical mechanism and positive status without a green identity.

### Primary

- **Accessible burnt orange** (`accent`): links, primary controls, selection and caret. Its dark counterpart changes both fill and foreground through semantic variables.
- **Trajectory orange** (`brand-orange`): conceptual routing trace and brand artwork, distinct from the small-text/action accent.

### Secondary

- **Ceramic violet** (`brand-violet`): routing geometry and optical mechanism.
- **Violet supporting ink** (`hero-support`): hero explanation and continuation copy; scoped dark supporting ink is recorded separately.
- **Positive violet, caution amber and danger red** (`status-*-fg/bg`): paired text/background states. Neutral statuses use stone.

### Neutral

- **Warm studio field** (`hero-ground-start`, `hero-ground-end`): landing hero's gentle vertical surface variation, separate from shared canvas.
- **Paper and stone** (`canvas`, `surface`, `surface-raised`, `surface-sunken`): page ground, fields/auth surfaces, dialogs and recessed code/navigation regions.
- **Charcoal and softened ink** (`ink`, `muted`): primary text and secondary/caption text.
- **Stone rules** (`border`): structural separators and navigation boundaries. **Violet focus** (`focus-ring`) identifies keyboard focus.

Dark tokens are theme assignments, not additional accents. Shared dark values apply through `[data-theme='dark']` and the pre-hydration system-preference fallback; explicit light overrides system dark. Hero dark ground/support overrides are scoped to `[data-theme='dark'] .stage`. Frontmatter `dark-` names document those assignments; runtime CSS retains the original semantic variable names.

### Named Rules

**The Two Oranges Rule.** Use the accessible accent for text and action controls; reserve the brighter brand orange for artwork and the conceptual trajectory.

**The Named State Rule.** Status color accompanies visible state text; unknown, demo, estimated and uncertain remain distinguishable words.

## Typography

**Display Font:** Playfair Display, with Georgia/serif fallback in shared styles.
**Body Font:** Biryani, with Segoe UI/sans-serif fallback.
**Label/Mono Font:** Biryani for controls; the system monospace stack for code and routing annotations.

Playfair's contrast supplies the public expressive voice; Biryani supplies readable explanation and operational hierarchy. `next/font/local` provides the local variables with swap behavior. Playfair's variable TTF supports weights 400–900; Biryani ships actual regular 400 and semibold 600 files. Intermediate requested weights are browser-selected/synthesized rather than additional shipped files.

### Hierarchy

- **Hero display:** `hero-display` is the strengthened two-line desktop promise. At 900px and below it becomes `clamp(3.2rem, 10vw, 5rem)`, line height 1.05 and natural wrapping.
- **Hero continuation:** `hero-continuation` introduces the ruled next section; at 900px it becomes 2.4rem, line height 1.2 and left alignment.
- **Public display/headline:** `public-display` serves secondary public H1s; `public-headline` serves landing continuation sections. Secondary public section headings also use Playfair at 2.4rem.
- **Read/operate titles:** `docs-title` uses Biryani at 2.4rem; `console-title` at 2rem. Narrow docs titles become 2rem at 640px; console titles become 1.75rem at 768px. Auth titles use Biryani 600 at 2rem.
- **Body:** `body` is the default rhythm; article prose uses `docs-body` and a maximum 72ch column. General main paragraphs also stop at 72ch; public leads have source-specific narrower measures.
- **Labels/code:** field labels use `label`; status pills use `status-label`. Custom code blocks use `code`, distinct from generic inline code at 0.875em. Tables and definition-list values use tabular numerals.

### Named Rules

**The Reading Voice Rule.** Use Biryani for documentation and operational titles and controls; preserve Playfair as the public expressive voice.

Font URLs, snapshot date, hashes and the honest `main` snapshot limitation are in `src/fonts/sources.json`. Both families carry SIL OFL 1.1 notices in `src/fonts`; no WOFF2 conversion or immutable upstream revision is claimed. Font licensing does not settle the pending project artwork/distribution license.

## Layout

Shared public shells stop at 1400px with padding `clamp(20px, 5vw, 76px)`. Landing continuation stops at 1600px with the same padding. Its sections separate by 96px vertically, reducing to 48px at 900px. Ruled editorial columns use wide 48–80px gaps and become one natural reading column on narrow screens.

The approved landing viewport has a slim masthead, centered promise, explanation and paired links over a panoramic bench. Desktop aspect ratio is 1505/1045 with container-relative coordinates measured from the approved composition. Plate width is 90.37% of the frame; these are component-specific measurements. At 900px the masthead wraps, frame becomes flow layout with `56px 20px 0` padding, actions stack at up to 340px wide, and the full plate and three labels remain visible. Desktop spatial motion starts at 901px.

Docs use a 224px sidebar, flexible content, 48px gap and 1600px outer limit. Articles add a 176px contents rail with 32px gap. At 1200px article contents move before the body; at 900px both the main sidebar and article outline become separate native disclosures, keeping the reading body close to the title; at 640px outer padding becomes 20px. Search is an open region.

Console/admin use a 232px sidebar and flexible task column; sidebar becomes 208px at 1100px. Main content stops at 1500px with `28px 48px 64px` padding. At 800px the shell becomes one column with an intrinsic sidebar row and flexible main row (`auto minmax(0, 1fr)`). The sidebar aligns to its content, uses a single column and `12px 20px` padding; account/navigation yield to a native menu while workspace/role/theme remain available. Main padding resolves to `16px 20px 48px`. Expanded destination lists use two columns within task groups. Forms wrap, direct selects stay within the available width, and definition lists stack; wide tables/code scroll inside their own region. The earlier 768px single-column description is superseded by the shared 800px boundary.

Auth has a story column and form column up to 500px with an 80px gap. At 1000px the gap becomes 40px; at 760px the form comes first in a single column, story stops being sticky, and decorative image/trailing story paragraph hide. Optional signup profile fields stay behind a native disclosure. Other source breakpoints are 960px for secondary public navigation rearrangement and 640px for its native menu.

The spacing scale records source steps, not a mandate that every measured coordinate become a global token. The sidecar catalogs implemented breakpoints.

## Elevation & Depth

Interface depth comes from tonal surfaces and one-pixel rules. There are no ambient card shadows. Physical shading lives in the generated bench image; scroll motion gently changes its position/scale. Dialogs use a scrim and raised surface.

### Shadow Vocabulary

- **Inset action feedback** (`box-shadow: inset 0 0 0 1px currentColor`): public/shared/console button hover edge, not an elevation tier.

### Named Rules

**The Surface Depth Rule.** Use paper/stone surface contrast and rules for interface structure; let the optical artwork carry the public physical depth.

The hero retains native CSS scroll-linked motion with no 3D runtime dependency. Supporting browsers at 901px and above, without reduced-motion preference, move the plate from `translateY(0) scale(1)` to `translateY(-2cqw) scale(0.97)` across the first 75vh of root scroll. Where CSS scroll timelines are unavailable, the public-only image island applies the same bounded transform from native scroll, scheduling at most one animation frame per scroll update and pausing while hidden or outside the viewport. Its server-rendered image stays still before enhancement; narrow and reduced-motion states keep that still image. The routing explanation is sticky at 48px on desktop. Its former view-timeline dash trace is superseded: `RoutingStory` observes the five prose stages at 901px and above when reduced motion is absent, using `IntersectionObserver` with `rootMargin: '-25% 0px -45% 0px'` and threshold 0. It changes discrete stage state without timers or a continuous rendering loop. Selection/tool/response opacity transitions use 320ms ease-out. Stage buttons and an All stages control provide direct exploration; all five prose entries remain readable. Narrow, reduced-motion, compact product and no-JavaScript source rendering start with the complete still geometry and all stages. Unsupported observers retain that overview. Reduced motion keeps the still scene and limits animation/transition to 0.01ms, one iteration and automatic scroll behavior. Button transitions use 150ms; hero controls use 180ms ease-out. Shared transform easing is `cubic-bezier(0.16, 1, 0.3, 1)`. These are source fallbacks; browser preference and no-JavaScript runtime checks remain separate evidence.

## Shapes

Circles, apertures and straight trajectories define the optical world. The original optical H has two uprights, a crossbar and a lens circle. Preserve aspect ratio and source brand-guide clear space (at least 12 SVG units); use favicon at tiny sizes, mark at 32px or larger and outlined wordmark at 144px or larger.

Small/medium corners serve controls; large corners serve auth/code/dialog containers; pills serve compact textual statuses. The hero has its own smaller control corner. Editorial containers are square, transparent and top-ruled. No new corner or shadow scale is introduced here.

Shipping sculpture is native-alpha `assets/plates/routing-plate.png` (2193 × 717), mirrored at `public/illustrations/redesign/routing-plate.png`; its exact generation prompt sits beside it. Older drafts are in git history. Auth/social reuse it. Exact SVG geometry serves routing/empty-state diagrams. Old `heimdall-hero-light.png` is historical and unused by the current hero.

Outlined logo/social lettering is built from licensed local fonts by `../../design/scripts/build-optical-brand.py`; authored SVG originals are not AI-generated. `../../design/scripts/export-assets.mjs` rasterizes and mirrors them. Regeneration replaces PNG metadata: re-embed the actual SVG source/rasterization origin in source/public PNGs and preserve the native image-generation prompt on the generated plate. Then run `../../design/scripts/record-assets.mjs` from repository root to record hashes and check existing brand asset tests. Do not attribute SVG exports to AI generation. Current manifest has 43 hashes; latest evidence reports 18 shipped PNG origin records and 8 passing brand tests. Those are prior recorded verification, not exports performed by this documentation pass.

## Components

### Buttons

Clear labeled actions with compact corners. Public primary/outline-secondary anchors use frontmatter variants, minimum height 46px, Biryani 600 at 0.9375rem and line height 1.35. Shared `Button`/`LinkButton` have minimum height 44px and inline `8px 16px` padding; console action buttons use `10px 16px`. Inline shared styles win over generic class defaults. Danger uses its status pair and current-color boundary.

Hover adds the inset edge; active moves down 1px. Keyboard focus is a 3px violet outline with 4px offset. Disabled/loading controls are disabled, opacity 0.6, with busy/status semantics. Hero controls have 5px corners and container-relative type; primary rest and hover use `var(--accent)` with `var(--text-on-accent)` foreground, and hover adds an underline. The earlier component-specific `#c43d0c` hover note is superseded; it is not a shared token. Existing public/shared sidecar button samples keep their own source variants; they do not model the hero as a new primitive.

### Chips

Statuses are textual pills with a one-pixel current-color border. `StatusLabel`/`StatusBadge` use the four pairs, 600 weight and compact padding. Shared mapping: live to positive; demo/estimated/uncertain/stale to caution; unknown to neutral. These are informational spans, not invented interactive filters.

### Cards / Containers

Editorial containers are transparent, top-ruled and vertically padded; console variants keep that open presentation. Doc start panels/one-time-secret notices use actual tonal surfaces. Auth cards use paper and large corners, with final source removing their border; dialogs use raised surface, large corners, boundary and scrim. Preserve these distinct roles.

### Inputs / Fields

Console `field` uses minimum height 44px, muted boundary and one-rem text. Shared primitives instead have inline `8px 10px` padding; auth fields are at least 48px with `12px 14px`; search is at least 48px with `12px 16px` and a stone boundary. Placeholder uses muted ink, caret uses accent, field focus reduces outline offset to 2px. Associate visible labels/hints/errors through IDs and `aria-describedby`; announce errors and expose required state through both native `required` and `aria-required` in shared inputs, selects and textareas. Textareas resize vertically.

Signup's optional company/team, role, intended-use and bio fields use a native disclosure beneath the required account fields. The summary has a 44px minimum target; its open state spaces the existing fields without adding a new surface or radius.

### Navigation

Public/docs navigation uses quiet sans-serif text, semantic destinations and current-page states. Current public destinations are underlined. Docs highlight accent on sunken surface. Console links use muted text; hover shows ink on surface and current shows accent on surface. The later global source rule determines current surface; earlier raised-surface declarations are not a new variant. Console destinations are grouped as Workspace, Configure, Routing, Run and inspect, and Manage; platform destinations retain their separate group. Links carry the selected workspace query, and the mobile summary names the current destination. Native `details`/`summary` supports mobile disclosure/keyboard access. Article outlines use a separate native disclosure at 900px and below; the title retains its canonical fragment ID. Hero navigation retains its measured desktop composition and natural narrow flow.

### Optical routing sequence

The hero plate is decorative (`alt=""`, `aria-hidden`) beside real HTML heading, links, illustrative caption and its ordered three-stage labels. The public explanation now uses five stages: Request, Constraints, Selection, Tools and Response. Exact `560 × 380` SVG geometry shows two excluded candidates, the eligible middle route, optional tool visibility and the response handoff. It is hidden from assistive technology because adjacent HTML supplies the full explanation. Stage controls expose `aria-pressed`; active prose is underlined, and visible evidence changes with the selected stage. The compact product reuse keeps the same stages without scroll observation. This authored sequence contains no live latency/price/benchmark claim and never executes tools. Sidecar geometry copies actual source linework in the complete overview state.

### Request preparation and recovery

One `PlaygroundComposer` owns complete-response and streaming modes, temporary key input, profile, published-policy reference, prompt and exports. `RequestFields` also serves route preview. Selecting an application's configuration copies its profile and bound policy without changing the key's scope; a labeled policy field offers published versions, and sample-prompt guidance remains local. The ruled readiness region lists known prerequisites and workspace-preserving destinations. Known not-ready disables live submission; unknown readiness is explicitly described. Status/output distinguishes connecting, receiving, completed, stopped/incomplete and error, with a real Stop control and no automatic retry. The key is cleared after each attempt; exports omit the secret.

Policy editing pairs a stroked fieldset for allowed/denied candidate IDs with the stored JSON review field. Guided edits preserve other fields; invalid JSON receives native validity and an announced error, and disables the guided fieldset. The server remains the authority for policy validity. Destructive key/application actions use native disclosures with consequence copy and a separately labeled action. Exact cost strings include currency and minor-unit labels; estimated, confirmed, uncertain and demo remain explicit.

Resource failures retain known account/workspace presentation and offer Retry this page, Workspace overview and Get support within that context. Platform 401, 403 and unavailable remain distinct states and cannot become operator-data previews. These are presentation/source contracts, not successful live journeys.

Code uses sunken regions, visible copy/language controls, local scrolling and feedback. Tables have captions/scoped headers and tabular numerals; empty data has text. Shared tabs support arrows/Home/End and roving focus. Dialogs move/trap/return focus, close on Escape and inert outside content. Preserve these behavioral contracts on new surfaces. Selection, caret, focus, link underlines and scrollbar colors are themed in shared CSS.

## Do's and Don'ts

### Do:

- **Do** preserve the accessible-action and decorative-trajectory orange roles.
- **Do** keep public display expressive and docs/console task text readable in the local font families.
- **Do** use open ruled sections and tonal surfaces according to the component's actual role.
- **Do** keep captions, status words, labels, focus and error recovery available without relying on color or motion alone.
- **Do** preserve natural narrow-screen order, local table/code scrolling and native account/navigation disclosure.
- **Do** preserve the still optical scene and complete routing overview when reduced motion, narrow layouts or unsupported motion APIs disable spatial movement.
- **Do** retain licensed-font notices, source artwork, exact generation prompts and truthful raster export provenance.

### Don't:

- **Don't** introduce green into the Heimdall identity.
- **Don't** stretch, rotate or add glow to the optical mark.
- **Don't** turn docs/operational tasks into the public theatrical scene or wrap every paragraph in a rounded card.
- **Don't** replace live HTML headings/actions with a painted screenshot or substitute picture-like SVG for the generated sculpture.
- **Don't** use decorative orange as default small-text/control accent or communicate status through color alone.
- **Don't** present illustrative routing, synthetic fixtures, unknown evidence or demo billing as verified live performance.
- **Don't** treat this specification or the five-fix ship verdict as live authentication, provider, legal, license or release approval.

Not canonized or repaired here: pre-existing overridden style declarations remain unchanged and are not new variants; inline shared primitive styles still take precedence over generic defaults. No doctor, detector or browser pass ran in this documentation task. Historical scope note: the earlier five-fix ship verdict and supplemental 320/768/1280px evidence applied to the preceding build; they do not establish acceptance of this extension. The current refinement's original `fix` review is preserved; `../../docs/frontend/impeccable-refinement-fix-verdict-2026-09-27.md` records the same reviewer's subsequent `ship` for the two scored corrections and archive framing only. It does not certify the whole surface. The source changes the five-stage narrative, shell boundary and hero hover described above; the former three-stage/view-timeline, 768px-shell and hover-literal descriptions are superseded.

Actual 200% zoom, system-theme/reduced-motion preference emulation, runtime no-JavaScript behavior, assistive-technology output and real touch hardware remain manual pilot checks. Protected previews use a synthetic, nonpersistent loopback fixture that refuses writes, not live authentication. Real Google/email/database lifecycles, provider/classifier and catalog activation, legal/license/release decisions and the separate backend budget seed/dispatch-unit discrepancy remain external gates. Source documentation and any local refinement verdict do not close them.
