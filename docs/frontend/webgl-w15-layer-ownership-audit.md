# W15/W16 — the layer-order hazards in the shared component classes

Date: 2026-09-28. This records what a layer-ownership audit of my own W15 work found
and fixed. The short version: **W15's visual result was correct, but three of its claims
were not**, and two of them were live regressions.

## What W15 did, and what it got wrong

W15 moved ten shared console/admin classes into `@layer components` with `@apply`, and
recorded that the styling "becomes Tailwind-owned in one verifiable change". That
overstated it. `components` is ordered **after** `legacy` (verified in the browser:
`@layer properties, theme, base, legacy, components, utilities`), so a components-layer
declaration beats a legacy one — and that cuts four ways.

### Hazard 1 — layers beat media queries

`components` outranks `legacy` _regardless of specificity or `@media`_. So an
unconditional property in the components layer silently defeats a legacy rule that only
applies at a narrow width.

**Real instance found:** the legacy sheet tightens `.heimdall-card` to `padding: 24px`
below 640px. W15's `py-7` is unconditional, so cards kept 28px of block padding on
small screens. Fixed by carrying the media query into the components layer:

```css
@media (max-width: 640px) {
  .heimdall-card {
    @apply p-6;
  }
}
```

Two other conditional legacy rules (`.heimdall-header .heimdall-button` at ≤1100px and
≤640px) were checked and are **dead** — `heimdall-header` no longer exists in the
markup — so they needed no porting.

### Hazard 2 — a restated property with a different value

The audit compared property _names_ first, which is not enough: a property present in
both layers is not automatically correct, because the components-layer **value** wins.

**Two real regressions found this way**, both invisible to a spot check because the
class still looked right:

| class                    | legacy effective value                         | W15 value                       | effect                                                            |
| ------------------------ | ---------------------------------------------- | ------------------------------- | ----------------------------------------------------------------- |
| `.heimdall-notice`       | `border: 0`, `border-radius: var(--radius-sm)` | `1px solid`, `var(--radius-md)` | notices **gained a border** and a larger radius, across 42 usages |
| `.heimdall-console-role` | `0.8rem`                                       | `text-xs` (0.75rem)             | role text 12.8px → 12px                                           |

Both "legacy effective" values come from a _later_ rule in the legacy sheet overriding an
earlier one, which a reading of the first `.heimdall-notice` rule alone would get wrong.
Fixed to `rounded-sm border-0` and `text-[0.8rem]`, and confirmed live: the notice now
computes `border-width: 0`, `border-radius: 6px`, and the role `12.8px`.

### Hazard 3 — split ownership defeats W16

A property the new definition does **not** restate still comes from the legacy layer. So
the rendering can be right while the class is owned by two layers, and W16 cannot delete
the old rule without silently losing those properties.

**Real instance:** `.heimdall-button`. W15 restated the geometry but not `font-size`,
`line-height`, `transition`, or the `:hover`/`:active` states — all still supplied by
legacy. Completed in the components layer, including a plain-CSS `transition` that keeps
its per-property easing.

### Hazard 4 — Tailwind's `translate` is not `transform`

Completing the button, I first wrote `active:translate-y-px`. Tailwind v4 compiles that to
the **`translate` property**, which _composes_ with legacy's
`transform: translateY(1px)` rather than replacing it — a 2px press instead of 1px. It is
now a plain `.heimdall-button:active { transform: translateY(1px) }`, and the emitted CSS
was checked to contain no `translate:` property for the class.

## How it was checked

1. **Compiled-stylesheet layer comparison** (`layer-ownership2.mjs`): parses the emitted
   `@layer legacy` and `@layer components` blocks, takes each class's _own_ rule — not
   contextual rules like `.heimdall-console-main .heimdall-field`, which legitimately stay
   separate — expands shorthands so `border: 1px solid x` compares against Tailwind's
   longhands, and reports both **unresettled** properties and **changed values**.
2. **Live computed-style measurement**: injected real elements for the classes and read
   `getComputedStyle` in the browser. This is what turned the static analysis into
   confirmed facts and separated real changes from parser artifacts.

Static analysis alone produced false positives — `calc(var(--spacing) * 7)` is 28px,
`var(--font-size-sm)` is 0.875rem, `flex-end` is `end`, `transparent` is `#0000`. Every
remaining "unresettled" entry was manually traced to one of: a shorthand/longhand naming
difference, or a value equal to the property's initial value (`transparent`,
`margin-inline: 0`). None are real.

## Final state

After the fixes the audit reports **no value changes for any of the ten classes**, and
every remaining "unresettled" entry is benign:

| class                                          | remaining                        | why it is benign                                     |
| ---------------------------------------------- | -------------------------------- | ---------------------------------------------------- |
| `.heimdall-card`                               | `border-top`, `background-color` | shorthand naming; `transparent` is the initial value |
| `.heimdall-notice`                             | `border-*-color`                 | border width is 0, so the colour is inert            |
| `.heimdall-inline-form`, `.heimdall-card-list` | `margin-right/left`              | `0` is the initial value                             |
| others                                         | none                             |                                                      |

## The lesson for W16

**This changes W16's method.** "Delete the superseded legacy rule" is only safe once that
rule's properties are all restated in `components` with the _same effective value_, and
its conditional forms are carried across too. The check to run before each deletion is
the ownership audit above, not a visual diff — a visual diff at one viewport would have
missed the 640px card regression entirely, and a spot check of a notice would plausibly
have been accepted as "it looks fine".

Also worth recording: this environment's browser viewport drifts between runs (observed
at 785, 877, 892 and 1000 CSS px), so the desktop branch briefly became reachable. The
desktop assertions could not be completed there because the tab that reached 1000px was
a _background_ tab, where the page never laid out (`frame` rect 0×0, `data-theme` unset).
The landing hero's desktop branch therefore remains **declaration-checked only**.
