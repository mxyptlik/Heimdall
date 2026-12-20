# W16 — removing the superseded legacy CSS

Date: 2026-09-28. Status: **in progress**. This records the pruning method, the one rule
that had to be kept, the bugs in my own tooling, and the verification gaps.

## 1. What was removed

| stylesheet                | before               | after               | change          |
| ------------------------- | -------------------- | ------------------- | --------------- |
| `app/globals.css`         | 1679 lines / 35.7 KB | 716 lines / 15.1 KB | −963 lines      |
| `app/console/console.css` | 462 lines / 9.9 KB   | 224 lines / 4.7 KB  | −238 lines      |
| **total CSS on the wire** | **14.8 KiB gzip**    | **11.7 KiB gzip**   | −3.1 KiB (−21%) |

258 rules removed in three passes. The reduction is real rather than deferred: nothing
was moved into `tailwind-theme.css` to compensate, and its size did not change.

## 2. The method, and why a grep is not enough

A class named in a **comment** is not a use, and a class produced by **string
interpolation** is a use that no literal scan will find. Both traps were live here:

- `.heimdall-console-main` and `.heimdall-surface-*` are discussed at length in comments
  in `site-chrome.tsx`, `console-shell.tsx` and `admin/layout.tsx`, so a naive grep calls
  them used; stripping comments first shows which ones actually appear in a `className`.
- `site-chrome.tsx` renders ``className={`${SHELL} heimdall-surface-${surface}`}`` — so
  `heimdall-surface-public`, `-docs` and `-auth` never appear as literals anywhere, yet
  all three are applied at runtime. A literal scan reports them as dead. **Deleting
  `.heimdall-surface-docs` would have removed `max-width: 1600px; padding-inline: 32px`
  (20px below 640px) from the `<main>` of every docs page.** That family is therefore
  listed explicitly as live, and the pruning refuses to touch it.

A rule is removed only when **every** selector in it can never match, where a selector
can never match if **any** class in it is orphaned — an orphaned ancestor is as fatal as
an orphaned subject. `:not(…)` bodies are stripped first, because a class inside `:not()`
does _not_ prevent a match.

Shared selector lists are the reason for the "every selector" rule: `.heimdall-ui-button`
is dead, but it appears in a list beside `.heimdall-console-main button:not(…)`, whose
rule is very much alive, so the rule stays and the dead alias rides along harmlessly.

## 3. Two bugs in the tool itself

Both were found by asking _why_ a rule that should have died had survived, rather than by
assuming the result was complete.

1. **Comments were not masked before parsing.** A comment immediately above a rule was
   absorbed into that rule's selector text, and because
   `/* Operate surfaces: persistent context, precise rows… */` contains a comma, the
   selector list split into fragments — one of which had no class at all, and a
   class-less fragment was treated as a live element selector. `.heimdall-console-navigation`
   survived for that reason. The fix is to replace each comment with equal-length
   whitespace, which removes it from parsing while keeping every byte offset valid.
   The affected rule was the only one of its kind: with the fix the tool found **1** more
   dead rule, not dozens.
2. **A guard that asserted the wrong thing.** The first guard checked that no class
   appearing in a deleted selector was still used — but a legitimate deletion can mention
   a live class as an ancestor (`.heimdall-surface-public > .heimdall-hero` is dead
   because of `.heimdall-hero`). The useful invariant is stronger and simpler: **no class
   that is still used may lose its last rule.** That is what the final guard asserts, and
   it reported 38 subjects before and 37 after, the one loss being the unused
   `.heimdall-console-navigation`.

## 4. Verification

**Static and build:** production build green; CSS 11.7 KiB gzip against a 30 KiB budget;
boundaries 252 files; lint clean; web 175/175; gateway 885/885 across 103 files.
Both stylesheets remain brace-balanced and the `@layer legacy` wrapper is intact.

**Browser, after the first pass:** all 15 public routes verified in a visible tab — one
`h1`, exactly one `main`, no horizontal overflow, hydrated, non-trivial document height.

**Browser, after the second (larger) pass:** nine of the fifteen routes re-verified
directly, plus `/` and `/docs` measured in visible tabs at `docH 6353` and `3023` with the
dynamic `heimdall-surface-*` classes still applied. The landing's invariants were re-run
and the two properties that matter most for this change both hold: the `heimdall-button`
component class still resolves (`min-height 46px`, radius `8px`, `font-size 15px`) with its
legacy rule deleted — which is what proves that rule was genuinely dead rather than
merely unused — and `heimdall-sr-only` still hides its element.

**Gap, stated plainly.** `/product`, `/setup`, `/signin` and `/signup` could not be
re-rendered in a browser after the second pass: they are dynamic routes that stream from
the server with a `loading.tsx` fallback, and the harness's browser window had gone to
the background, where a hidden tab never finishes processing the stream. They were
instead checked from the server-rendered response — `200`, no error markers, stylesheet
present, `heimdall-surface-*` applied — but **HTML and computed layout are not the same
claim**, and these four routes should be re-checked in a browser before W16 is called
done. The same limitation is why W17 still lists console/admin browser verification as
outstanding.

**A trap worth recording:** an old tab that had been left open showed the routing story's
heading un-scaled and its band missing, which looks exactly like a regression from the
pruning. It was stale — its markup still carried `heimdall-route-experience`, a class the
migration had already removed — so it had been rendering against a stylesheet that no
longer contained that rule. A stale tab is not evidence, and the class attribute is what
distinguishes the two cases.

## 5. The dynamic compatibility class, removed

`site-chrome.tsx` built its surface class by interpolation —
``className={`${SHELL} heimdall-surface-${surface}`}`` — which made three class names
that appear nowhere in the source yet are applied at runtime. The shell now carries a
small `SURFACE` map instead:

```ts
const SURFACE: Record<'public' | 'docs' | 'auth', string> = {
  public: '',
  docs: 'max-w-[1600px] px-8 max-[641px]:px-5',
  auth: '',
};
```

Only the docs surface needed anything: it takes a wider measure than the prose surfaces
and its own gutters. With the interpolation gone, the nine `.heimdall-surface-*` rules
became genuinely dead and were removed — so **nothing that styles this shell is now
unreachable by searching for its name**, which was the real cost of the compatibility
layer rather than its byte count.

Verified: `/docs` still computes `max-width: 1600px` and `padding-left: 32px`.

## 6. A 1px hole in every breakpoint I wrote, and the fix

Worth recording because it is the kind of defect that hides in plain sight and cannot be
seen at any ordinary viewport size.

Tailwind's `max-[900px]:` does **not** mean `max-width: 900px`. It compiles to
`@media not all and (min-width: 900px)` — that is, `width < 900`. The retired stylesheet
used `@media (max-width: 900px)`, which is `width <= 900`, beside `min-width: 901px`.

So pairing `max-[900px]:` with `min-[901px]:` left **exactly 900px with neither branch**.
For the hero that is not a cosmetic difference: `display`, `position`, the grid template
and the type scale are all decided by those two variants, so at that one width the
composition would fall back to initial values — a broken hybrid rather than a shifted
breakpoint. The same pairing applied to `home-sections` and `routing-story`.

The faithful translation of `width <= 900` is `max-[901px]:` (`width < 901`), which tiles
exactly with `min-[901px]:`. **122 occurrences** in the hero, the sections and the story
were changed, plus 13 in `docs-shell.tsx` and the docs landing page, and the emitted
`not all and (min-width: 900px)` query is gone from the compiled stylesheet.

Note that `max-[640px]:`, `max-[760px]:`, `max-[800px]:`, `max-[1000px]:` and
`max-[1100px]:` are also in use. Those have **no `min-` counterpart**, so they produce no
hole — only a 1px shift, where the mobile override stops applying at exactly the boundary
instead of one pixel later. They are left as they are and recorded here: an exact
translation would be `max-[641px]:` and so on, and the change is mechanical if it is ever
worth making. The variant that was actively broken is fixed.

## 7. One observation, not acted on

The streamed HTML contains `id="main"` twice: once on the `loading.tsx` fallback and once
on the page's own `<main>`. React replaces the fallback, so the live DOM has exactly one,
as every hydrated check confirms. It is noted here because it would be a duplicate-id
problem for any non-JS consumer, and because it belongs to the streaming setup rather
than to this migration. Not changed: it predates this work and touching it would alter
the loading behaviour that W17 verified.

## 8. The legacy duplicates of the shared component classes

The ten classes W15 moved into `@layer components` still had their original rules in the
legacy sheet. Those rules were already losing every property they declared — `components`
is ordered after `legacy` — so they were dead weight, and the layer-ownership audit
(§`webgl-w15-layer-ownership-audit.md`) is what established that the components layer
covers them completely, including the `<=640px` form of `.heimdall-card`.

**Fourteen rules removed** — eight from `globals.css` (`.heimdall-button`,
`.heimdall-button:hover`, `.heimdall-button--secondary`, `.heimdall-lede`,
`.heimdall-card` ×2, `.heimdall-notice` ×2) and six from `console.css`
(`.heimdall-console-role` ×2, `.heimdall-inline-form` ×2, `.heimdall-field`,
`.heimdall-card-list`). `globals.css` 683 -> 629 lines, `console.css` 220 -> 190,
total CSS 11.7 -> **11.4 KiB gzip**.

### The first attempt over-deleted, and the measurement only caught part of it

The first script decided from a selector's **subject**, so a _contextual_ rule counted as
a duplicate whenever its subject happened to be a target class. That removed
`.heimdall-inline-form > .heimdall-field { flex: 1 1 200px; max-width: 100% }`,
`.heimdall-console-main .heimdall-card`, `.heimdall-console-main .heimdall-lede` and
their media-query forms — rules whose **ancestors are live classes**, so they were
load-bearing, not duplicates.

Comparing computed styles before and after caught exactly one of those losses (a
`max-width` on `.heimdall-field`), because the comparison is per element and cannot see
a rule the page never matched. **That is the transferable lesson: a computed-style
comparison is necessary but not sufficient.** The backup made the fix cheap — restore,
tighten the predicate, re-run.

The corrected predicate requires a selector to **be** the class: one compound, no
ancestor, no combinator, no pseudo-element, with pseudo-classes stripped first (so
`.heimdall-button:hover` still qualifies and is correctly removed, since the components
layer restates both hover behaviours). On re-running, the computed styles differed in
**zero** properties across four console routes covering eight of the ten classes.

### Verified

Web 175/175, gateway 885 (re-run with the three new console-route tests), boundaries 252,
lint clean, build green. The four dynamic routes that could not be re-rendered earlier
were re-checked while the local gateway and a session were available: **all fifteen public
routes pass** (one `h1`, one `main`, no horizontal overflow, hydrated), which closes the
verification gap recorded in §4.

## 9. Unused dependencies and dead assets: none, and how nearly that was wrong

W16 also asks for unused dependencies and dead assets. The answer for this repository is
**zero of each** — but only after two scans were corrected, and both errors were in the
dangerous direction (reporting something live as removable).

**Assets.** The first scan searched `src`, stylesheets and two docs, and reported **28 of
34 public assets unreferenced** — including the PWA icons, the brand marks, the social
cards, `sitemap.xml` and `llms.txt`. All false. A public file does not have to be
_imported_ to be live: it can be fetched at a path built at runtime, consumed by a crawler,
or written into metadata. Re-running against **every text file outside the build trees**
(1751 files) reduced the count to **0**. The lesson is the same shape as §11: a scan's
_scope_ is an assumption, and widening it is cheaper than acting on the result.

**Dependencies.** The first scan flagged `ajv` in `apps/gateway` as having no import. It is
used — `packages/console-contracts/src/validate.ts` calls
`require('ajv/dist/2020.js')`, and the scan's pattern required `/` immediately before the
closing quote, so a **subpath import** slipped through. A matcher that only accepts a bare
package name will report every subpath import as unused.

**One thing found along the way, left alone.** `.kilo/worktrees/buttercup-door/` is a
second checkout of this repository inside the working tree, 1.9 MB. It is gitignored, so
it cannot be committed, but it duplicates source files and will pollute any repo-wide
search — it accounted for most of the first `ajv` result. It is another session's
worktree, so it was **not deleted**; it is recorded here as something to be aware of when a
search returns unexpected hits.

## 10. `DESIGN.md` and the token manifest

`apps/web/DESIGN.md` is the design-system record, and one paragraph of it was **stale in
a way that mattered**: its source list named `src/components/home-hero.module.css`, a
file the landing migration deleted, and did not name `src/styles/tailwind-theme.css`,
the file that now bridges the tokens into utilities. A design record that points at a
deleted file and omits its own token bridge is worse than silent — it reads as
authoritative. That paragraph now names the real sources, states that utilities resolve to
`var(--token)` through `@theme inline`, and records the **layer order and why it is
load-bearing**: unlayered CSS outranks layered CSS regardless of specificity, so the
legacy sheet sits deliberately below the utilities, and before that was corrected a stray
unlayered rule silently defeated every utility.

**The token manifest was asserted, not verified.** `tokens.css` records the master's
SHA-256 in its header — `90E5F0AB…` — and cites itself as a checksummed delivery copy,
but **nothing checked it**. The claim was true (verified by hand) and free to drift.

A test now computes the master's digest and compares it to the recorded value, and it was
checked in both directions rather than assumed: mutating the recorded hash makes it **fail**
with `the master token file has changed since this copy was taken`, and restoring the file
makes it pass — which also proves the restore was byte-exact. Web suite 175 -> **176**.

## 11. The method that carried the console block, and its two lessons

The console and admin block was the largest single migration left, so the method is worth
recording rather than leaving implicit in the result.

**It is contextual, not duplicated.** `heimdall-console-main` styles a page's `h1`, `p`,
`dl` and `table` from one ancestor so that twenty pages carry no typography classes.
Nothing had replaced it, so it could not be deleted — only outgrown or re-expressed.

**Verified before and after by computed style, never by eye.** A digest of the container,
`h1`, `h2`, `p`, `main > section`, `.heimdall-card`, `dt`, `dd` and `button` was captured
across ten console and admin routes before the change, and compared property by property
after — the same method that verified the hero, the sections and the duplicate removal.

Two lessons from those earlier passes applied directly, and both are the kind that only
show up when a deletion is measured rather than reasoned about:

1. **Compare every class the page touches, not one probe per page.** The duplicate removal
   over-deleted rules whose loss a single probe could not see (§8).
2. **A computed-style comparison cannot see a rule the page never matched**, so a deletion
   predicate still has to be argued rather than only measured — which is exactly what §13
   then demonstrated from the other direction, when an argument that _felt_ sound
   (`base` cannot outrank `components`) turned out not to cover the case at hand.

## 12. `heimdall-console-main` moved into `@layer components`

The last compatibility layer is out of the legacy sheet. **31 rules removed** — 27 from
`console.css`, 4 from `globals.css` — and the whole block re-expressed with `@apply` in
`@layer components`, next to the ten shared component classes.

| stylesheet           | start of W16 | after the duplicates | now     |
| -------------------- | ------------ | -------------------- | ------- |
| `globals.css`        | 1679 lines   | 629                  | **616** |
| `console.css`        | 462 lines    | 190                  | **79**  |
| `tailwind-theme.css` | 308 lines    | 308                  | **402** |

**Total CSS is 11.6 KiB gzip, up 0.2 from 11.4.** That is recorded rather than smoothed
over: `@apply` expands to utilities, some of which duplicate declarations Tailwind had
already emitted for other reasons, so a small rise is the honest cost of expressing this
block in the same vocabulary as everything else. The alternative — leaving it in the legacy
sheet — is how it came to be the last piece of un-migrated CSS.

### The decision, stated plainly

The plan's end state is that Tailwind owns component styling, and the W15 audit already
settled that a shared class may live in `@layer components` rather than being expanded
into utilities on every element. This block is the same case at a larger size: it styles a
page's `h1`/`h2`/`h3`, `p`, `dl`, `table`, `pre`, `button` and `[role='alert']` from
one ancestor so that twenty pages carry no typography classes. Expanding it into utilities
would mean editing several hundred elements, and the class would still have to stay for the
container's own layout — so the W15 trade was taken again, deliberately and on the record.

### Two effective values preserved rather than tidied

1. **`.heimdall-card` inside the console is 28px block and zero inline.** The inline zero
   came from a later rule in `globals.css` beating `console.css`'s `padding: 28px` on
   source order, because `console.css` is imported at the top of `globals.css` and the
   sheet's own `@layer legacy` block follows it. The merged rule states the resolved
   result, not either original.
2. **`h2` weight is now explicit.** It set size and tracking only and inherited the user
   agent's bold — 700. Preflight (§13) replaces that default with `inherit`, so the rule now
   states `font-bold`: the same 700, no longer dependent on the reset.

The container's block-start padding is 16px below 800px, not the 24px an earlier rule in the
same media block sets: a later rule overrides it, so the merged utility carries the winner
rather than both.

### Verified

**Zero computed-style differences** against the pre-migration baseline for the container,
`h1`, `h2`, `p`, `main > section`, `.heimdall-card`, `dt`, `dd` and `button` across ten
console and admin routes captured before the change. One apparent difference — a button's
`color` — resolved to the page having loaded in dark theme; forcing light gave the exact
baseline value. All **twenty console and admin routes** re-swept with no error and a
heading present. Web 176/176, boundaries 252, lint and build clean.

## 13. Preflight: enabled, and verified by a settled two-build comparison

**Outcome: imported, and kept.** `globals.css` carries
`@import 'tailwindcss/preflight.css' layer(base);` (verified present in the emitted CSS, not
just in source). This section records why the first attempt was reverted, what had to be
stated explicitly first, and the measurement that now leaves no unclassified difference.

### Why the first attempt came back

The reasoning was that preflight is emitted into `base`, and the declared order
`theme, base, legacy, components, utilities` means a lower layer loses to a higher one
regardless of specificity, so preflight can only affect elements nothing else styles. That
reasoning is **correct as far as it goes, and it was not sufficient:**

> Preflight does not _override_ the components layer. It replaces the **user agent default**
> for every property no rule sets.

The clearest case was the console `h2`: its rule set size and tracking and deliberately left
weight to the user agent, so preflight's `h2 { font-weight: inherit }` took bold away — 700
to 400 on `/console/settings` and on `/`. It was reverted, and the re-capture confirmed the
values returned.

### What had to be stated explicitly

- **Heading weights.** `font-bold` now appears on the console `h2`, the three landing
  workload `h3`s, the five routing-story step `h3`s and the six markdown article `h2`s —
  every heading that was relying on the user agent's bold.
- **Anchor underlines.** Preflight's `a { text-decoration: inherit }` removed the underline
  from links that relied on the user agent default: ten on `/`, five in a docs article.
  Restored with an explicit `a { text-decoration: underline }` in `@layer base`, in
  `tailwind-theme.css`, which is imported after preflight — same layer, later rule. Component
  and utility rules still win (`no-underline`, `.heimdall-button`).

### The measurement

A settled two-build comparison, not a before/after in one build:

1. With preflight **off**, the accepted design was captured for `/` (79 elements),
   `/docs/guides/recipes` (133) and `/console/settings` (73) at 800px, theme pinned light.
2. With preflight **on**, the same three captures were taken and compared property by
   property — 33 properties across every heading, paragraph, list, `dl`, table, form
   control, media element, link and button inside `main`.

Three parts of the protocol matter because each was a trap that produced a wrong answer
first:

- **Hydration had to be forced.** The managed browser defers hydration for a hidden tab; the
  page then sits on its streamed Suspense fallback ("Loading your page…") and every style
  read is of the fallback. Asking for a screenshot activates the renderer and the swap-in
  completes.
- **Transitions had to finish.** `getAnimations()` must be empty, and the digest must come
  back byte-identical twice. The first baseline had caught two `Start building` buttons
  mid theme-transition at `rgb(217,118,76)` and `rgb(246,156,110)`; settled, both are
  `rgb(173,61,24)`. The apparent colour regression was the measurement, not the change.
- **The comparison had to be property-complete.** An earlier pass appended two border-width
  properties to the follow-up capture only, so every element reported them as changed
  (missing key ≠ different value). One capture script, used on both sides.

### What remains, classified rather than fixed

- **`border-style: none → solid` on zero-width sides** — 64 elements on `/`, 128 in the docs
  article, 31 in the console table. Every differing side measures `0px` (for example an `li`
  with `border-t` is `1px 0px 0px 0px`), so nothing renders differently.
- **Replaced-element normalization** — `img/svg { display: block; vertical-align: middle }`.
  The only element whose layout actually changes is one inline diagram `svg` (`inline` →
  `block`), whose containing block loses a baseline descender gap of a few pixels. Accepted
  as the standard Tailwind normalization; reversible per element with `inline` /
  `align-baseline` utilities if that ever matters.

CSS rose 11.6 → **12.5 KiB gzip** (budget 30). Web 176/176, lint and bundle green.

### One honest limitation

The docs-route post-fix comparison could not be re-run: the managed browser window became
unavailable mid-session and new navigations stopped hydrating. The docs residual before the
underline fix was exactly the five plain links; the same rule was measured removing every
link difference on `/`, the console showed none, and the emitted CSS shows the rule as the
last rule in the `base` layer after preflight, with those links carrying no decoration of
their own. That is inferred from a verified mechanism, and it is recorded as such.

## 14. Where the legacy sheet ended up

For the record, since W16 is otherwise complete:

| stylesheet            | start of W16         | now               |
| --------------------- | -------------------- | ----------------- |
| `globals.css`         | 1679 lines / 35.7 KB | **616 lines**     |
| `console.css`         | 462 lines / 9.9 KB   | **79 lines**      |
| total CSS on the wire | 14.8 KiB gzip        | **11.6 KiB gzip** |

What remains in `globals.css` is deliberate: element defaults (`*`, `html`, `body`, `a`,
headings), `heimdall-sr-only`, the contextual rules the shared classes still use, and the
rules for the classes that are still in markup. Nothing in it is superseded — the
superseded rules are what the three passes removed.
