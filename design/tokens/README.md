# Heimdall design tokens (FE007)

`heimdall.css` is the master token file; `heimdall.json` is the machine-readable mirror. The web
surface consumes a delivery copy at `apps/web/src/styles/tokens.css` and verifies contrast in
`apps/web/test/tokens.test.ts`. Do not hand-edit a delivery copy; change the master and re-copy.

## Colour roles

| Role                                                  | Purpose                                                      |
| ----------------------------------------------------- | ------------------------------------------------------------ |
| `--canvas`                                            | page background                                              |
| `--surface` / `--surface-raised` / `--surface-sunken` | cards, raised panels, insets                                 |
| `--ink` (`--text-primary`)                            | primary text                                                 |
| `--muted` (`--text-secondary`)                        | secondary text and metadata                                  |
| `--accent`                                            | brand/action; `--text-on-accent` is the readable label on it |
| `--border`                                            | separators and control outlines                              |
| `--focus-ring`                                        | visible keyboard focus (never removed)                       |
| `--status-{neutral,positive,caution,danger}-fg/-bg`   | status chips; text always accompanies colour                 |

Verified text pairs (WCAG 2.x, target AA ≥ 4.5 for body text) in **both** themes:
`ink/canvas`, `muted/canvas`, `ink/surface`, `text-on-accent/accent`, and each `status-*-fg` on its
`status-*-bg`. The test computes relative luminance itself, so a colour change re-runs the check.

## Type, space and motion

- Type scale `--font-size-xs…3xl` with `--line-tight`/`--line-normal`.
- Space scale `--space-1…8` (4px base). **Console density differs from marketing spacing by using
  tighter space steps for the same type scale**, not by shrinking type below the accessibility
  floor.
- Radii `--radius-sm/md/lg/pill`; motion `--motion-fast/normal`.
- `prefers-reduced-motion: reduce` collapses animation/transition durations and `scroll-behavior`.

## Status vocabulary (must not depend on colour)

`live`, `demo`, `estimated`, `reserved`, `confirmed`, `uncertain`, `unknown`, `stale`,
`unavailable`. Each is rendered with the `StatusLabel` component: text plus a tone. `unknown` is
never shown as `0`; `demo` is always labelled; `uncertain` is never presented as a success.

## Fonts

The system-font stack (`--font-sans`, `--font-mono` in `apps/web/src/app/globals.css`) is used as
supplied. **No font binaries are bundled.** If an open font is packaged later, pin its version and
retain its real license.
