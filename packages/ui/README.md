# @heimdall/ui — accessible shared components (FE013)

Presentation-only React components used by the public site, docs and console. Styling uses the
semantic tokens from FE007. This package never imports gateway internals, the upstream harness or the
testkit.

## Components

| Export                                           | Notes                                                                                                      |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------------------------- |
| `Button`, `LinkButton`                           | visible label, focus style, disabled/`aria-busy`; navigation uses a real `<a>`                             |
| `Spinner`, `Skeleton`                            | `role="status"` with a screen-reader label                                                                 |
| `StatusBadge`                                    | `live`/`demo`/`estimated`/`uncertain`/`unknown`/`stale` tones; **always renders text**, never colour alone |
| `UnknownValue`                                   | renders `—` with an accessible "not available" label; never `0`                                            |
| `Field`, `Input`, `Textarea`, `Select`, `Switch` | label association, `aria-describedby` for hint/error, `role="alert"` errors, `aria-required`               |
| `Dialog`                                         | `role="dialog"` + `aria-modal`, focus moves in, Tab trapped, Escape closes, focus restored                 |
| `Tabs`                                           | `tablist`/`tab`/`tabpanel`, `aria-selected`, roving tabindex, arrow/Home/End keys                          |
| `DataTable`                                      | `<caption>`, scoped column headers, explicit empty state (`role="status"`)                                 |
| `Pagination`                                     | labelled Previous/Next, disabled at bounds, `aria-live` summary                                            |
| `CodeBlock`                                      | copy action strips presentation line numbers; caller supplies placeholder values only                      |

## Accessibility coverage (tested)

`pnpm --filter @heimdall/ui test` runs jsdom + Testing Library cases for: accessible button name and
busy state, labelled form controls with error announcement, dialog focus trap + Escape + focus
restore, tab arrow-key navigation and selection, table caption/scoped headers/empty state, pagination
bounds, and code-copy line-number stripping. Automated contrast of the token pairs is in
`apps/web/test/tokens.test.ts`.

## Commands

```bash
pnpm --filter @heimdall/ui typecheck
pnpm --filter @heimdall/ui test
```

Playwright-based journeys and rendered-UI accessibility scans are FE054/FE058 scope.
