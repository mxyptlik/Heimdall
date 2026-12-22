# W14 — landing hero converted from its CSS module to Tailwind

Date: 2026-09-28. This supersedes `decision-hero-css-module.md`, which argued the
opposite and has been deleted. That document's reasoning was sound given what it
assumed, but two things it assumed turned out to be false (see §2), so the conversion
was done after all.

**Artifact:** `apps/web/src/components/home-hero.tsx`, 92 lines → utilities.
**Removed:** `apps/web/src/components/home-hero.module.css` (565 lines, 79 rules,
112 declared custom properties). Recoverable at `HEAD` — it was tracked.

## 1. What the conversion had to preserve

The hero is not ordinary layout. It is a **design-plate overlay**: the composition is
pinned to `aspect-ratio: 1505 / 1045`, and every element is absolutely positioned at a
percentage derived from that artwork, with type sized in `cqw` under
`container-type: inline-size` so the whole thing scales as one unit.

## 2. What the earlier "keep it" decision got wrong

1. **The context-switching problem did not exist.** The same markup is _not_ reused
   between the masthead and the plate — the masthead links and the plate's headline,
   intro, actions and stage labels are separate elements. So there is no need for
   parent-context variants, which was the main thing that made a faithful translation
   look impractical.
2. **The named coordinates survive.** Tailwind v4's `w-(--r-start-w)` syntax compiles to
   `width: var(--r-start-w)`, so the plate percentages stay named in
   `tailwind-theme.css` instead of becoming anonymous bracketed numbers. The objection
   that this would trade a readable plate mapping for "bracket soup" was wrong.

It is also worth recording what was _right_ about that document: it correctly
identified that `container-type` and the `aspect-ratio` are load-bearing, and that the
percentages only hold at the plate's proportions.

## 3. How it was written

- **Disjoint variants for every property that changes across the break.**
  `min-[901px]:` and `max-[900px]:` are mutually exclusive, so they cannot collide.
  A base utility plus a `max-` override of a _different_ utility name would have been
  a silent coin-flip, because the generated sheet's order between two different
  utilities is not something the markup controls. This is the main correctness
  technique in the file.
- **Dead declarations dropped, not carried.** The old file declared values that a later
  rule in the same file always overrode.
- Special cases kept exactly as they were, because rounding them to a token would have
  changed the rendering: the actions' radius is `5px` and **is not a token**
  (`--radius-sm` is 6px), so it is `rounded-[5px]`.

## 4. Verification

**Mobile branch (≤900px) — pixel-verified.** Rendered in a real browser at an 800px
viewport, before and after. The two full-viewport screenshots are **byte-identical**
(SHA-256 `8AA63F10…B62095`, 52,986 bytes each), and a probe of 20 bounding rectangles
plus 15 computed-style groups matched exactly: `docH 6561`, header `137px`, headline
`80px/84px/-2.8px`, actions `340x48`, plate `745x243.56`, sequence `12px` gap with
`240.33px` columns.

**Dark branch — verified.** Forcing `data-theme="dark"` resolves
`--hero-ground-start: #27221f`, `--hero-ground-end: #1c1917`,
`--hero-support: #d5c7e5`, the frame gradient to `rgb(39,34,31) → rgb(28,25,23)`, and the
intro to `rgb(213,199,229)`.

**Desktop branch — declaration-level only. Not pixel-verified.** This is a real gap and
should not be read as equivalent to the mobile result:

- The browser viewport is fixed at 800px and **no viewport/resize tool exists** on this
  harness, so the `min-width: 901px` branch cannot be rendered locally.
- The standard workaround — rendering the page in a sized `<iframe>`, whose media
  queries evaluate against the frame — is **correctly blocked** by the app's own
  `Content-Security-Policy: frame-ancestors 'none'` and `X-Frame-Options: DENY`. That
  header is deliberate clickjacking protection and was **not** weakened to make testing
  easier.

Instead, `hero-parity.mjs` checked the desktop declarations against the archived
original: 43 variables referenced outside the mobile block, all still present; 113
numeric literals, of which 37 were flagged and **every one traced to a declaration the
old file always overrode** (for example `--r-headline-cap: 79px`,
`--r-section-heading-w: 65.78%`, and the dead `#141518`/`#363352`/`#66666c` colours);
69 declared-but-unused variables confirmed dropped. This catches typos and dropped
properties. It does **not** prove the desktop branch paints correctly.

## 5. Two defects the verification caught

Both were introduced by the translation and would have shipped silently:

1. **Lost line-height on the masthead.** The old grouped rule set `line-height: 1.2`
   on every positioned element; the masthead links did not restate it. Without it the
   wordmark grew from `44px` to `48.95px` (the display font's `normal` leading), which
   pushed the whole header from `137px` to `141.95px` and shifted every section below by
   4.95px. Fixed with `leading-[1.2]` on the masthead group.
2. **Frame gradient scoped to one breakpoint.** The gradient was written as
   `min-[901px]:bg-[…]` although the original applied it at every width, so the mobile
   frame lost its background (`background-image: none`). Fixed by making it unvariant.

Both were found by the numeric probe, not by eye. This is the argument for doing this
kind of migration with measurements rather than by comparing screenshots of a page you
have already convinced yourself is fine.

## 6. Expected, immaterial differences

The component now uses the repository's `font-sans` / `font-display` / `font-mono`
tokens rather than the module's shorter stacks, so the computed `font-family` gains
`Georgia` (display) and `SFMono-Regular, Menlo` (mono) as _trailing_ fallbacks. These
sit after the self-hosted face and its metric-adjusted fallback, so they are never
reached; the first family is unchanged. Recorded rather than hidden.

## 7. Still to do on the landing

The hero is done. `home-sections.tsx` and `routing-story.tsx` still carry **24 legacy
`heimdall-*` classes** (~80 rule references in `globals.css`):
`heimdall-home-sections`, `heimdall-control-details`, `heimdall-workload-editorial`,
`heimdall-home-code`, `heimdall-home-faq`, `heimdall-home-final`, `heimdall-actions`,
`heimdall-home-footer`, `heimdall-brand`, `heimdall-diagram-caption`,
`heimdall-button`, and the `heimdall-route-*` / `heimdall-routing-*` family. W16's CSS
removal cannot finish until those are migrated or explicitly justified.

## 8. The rest of the landing, and the regression that exposed

`home-sections.tsx` and `routing-story.tsx` are now on utilities too, as is the theme
toggle. The remaining `heimdall-*` names on the surface are `heimdall-button` (owned by
`@layer components`) and `heimdall-sr-only`.

**A regression the migration caused, and how it was caught.** The retired container
carried two _descendant_ rules — `.heimdall-home-sections > section` (band padding and a
rule beneath) and `.heimdall-home-sections h2` (the display type scale). Those styled
`RoutingStory`'s section and heading **from a distance**, because the story renders as a
direct child of that container. Removing the container class therefore silently dropped
the story's band padding and its heading font: the heading fell back to body font at
weight 700. The first pass of verification missed it because it asserted only on the
headings whose classes had been written explicitly.

`RoutingStory` now exposes `sectionClassName` and `headingClassName` hooks. The landing
passes them; the `/product` compact usage deliberately passes neither, which preserves
that page exactly (verified: gap 48px, margin-top 80px, `static`, `min-height: 0`, 24px
padding, no band and no display heading).

This is the mirror image of the layer hazard in the W15 audit: there, a layer
out-ranked a media query; here, a _descendant_ selector out-ranked nothing and simply
vanished with its ancestor. Both are cases where the thing that breaks is not in the
file being edited.

## 9. Verification of the interactive parts

The story's state styling is keyed on `data-*` attributes rather than on duplicated
JavaScript conditions, so it was verified by driving the real controls and reading the
computed styles after the transitions settled:

| press    | candidate `data-excluded` | candidate opacity | selection `data-visible` | selection opacity | selection `stroke-dashoffset` |
| -------- | ------------------------- | ----------------- | ------------------------ | ----------------- | ----------------------------- |
| at rest  | true                      | 0.45              | true                     | 1                 | 0px                           |
| Request  | false                     | 1                 | false                    | 0.18              | 1px                           |
| Response | false                     | 1                 | true                     | 1                 | 0px                           |

The active stage's heading underlines in brand violet (`rgb(116, 96, 168)`) and the
pressed control takes the same border colour through the `aria-pressed:` variant. The
stroke transition reports `stroke-dashoffset, opacity` at `0.6s, 0.32s` with
`cubic-bezier(0.16, 1, 0.3, 1), ease-out` — the legacy values. Mid-transition readings
(0.164px, 0.65 opacity) confirmed the transitions actually run rather than snapping.

## 10. Emission check

`308` class tokens were found across the rendered page, and **every one** resolves to a
rule in the compiled stylesheet — `0` missing. This is the only check that covers the
desktop-only utilities, which cannot be rendered here, and it is worth keeping: an
arbitrary value that Tailwind cannot parse is dropped silently, the class does nothing,
and at the mobile breakpoint a fallback often still looks plausible. Two false alarms
came from the check itself rather than the code (Tailwind emits `0.2em` as `.2em`, and
appends `:hover`/`:before`/`:where(…)`/attribute selectors to the escaped class), so
it now matches on a substring of the selector list instead of an exact rule opening.

## 11. A defect in the ledger itself

Reviewing these records turned up a defect in them: my earlier status edits sliced the
row at the pipe **before** the status cell and never re-added it, so from that point the
description and the status were concatenated inside a single Markdown cell for W14, W15
and W16. The rows are now well formed. A separate, pre-existing defect was found in W07:
an unescaped `|` inside its status text, which splits a cell — that pipe is now
escaped, with the surrounding text preserved verbatim rather than rewritten. A check
that every `| Wnn ` row has a consistent pipe count and a recognisable status now
guards against a recurrence.

A third instance surfaced later, while recording W16: replacing a status cell with a
slice that ended at the wrong pipe left an **empty trailing cell** on that row — five
cells where the table has four. It is cosmetic rather than corrupting, which is exactly
why it needed a mechanical check to notice: the row still had a valid status and rendered
without error. All rows are now verified to carry exactly four cells.
