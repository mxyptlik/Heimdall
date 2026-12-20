Method: isolated Assessment B (`/root/impeccable_critique_b`), detector and browser evidence. Assessment A and prior review reports were not read.

# Heimdall current frontend — Assessment B

Date: 2026-09-27. Stable target: `apps/web/src` and markup in `packages/ui/src`. Browser target: the existing `http://127.0.0.1:3100/` preview, with the separate loopback-only synthetic visual fixture on port 4181. This is evidence for the current interface, not real authentication, database, permission enforcement, provider, or release acceptance.

The interface has a coherent optical identity and readable operational surfaces. The browser evidence also establishes narrow-screen defects that the detector did not catch, a source-supported dark hover contrast defect, and permission/recovery presentation that needs attention. The deterministic results are design-system advisories; they do not establish 45 user-visible defects.

## Deterministic scan

Exactly one new detector invocation ran, from `apps/web`:

```text
IMPECCABLE_HOME=C:/Users/User/AppData/Local/Temp/heimdall-impeccable-runtime
IMPECCABLE_SKILL_DIR=C:/Users/User/.codex/plugins/cache/openai-curated-remote/impeccable/4.3.1/skills/impeccable
C:/Users/User/AppData/Local/Temp/heimdall-impeccable-runtime/bin/0.1.5/impeccable.exe detect --json src ../../packages/ui/src
```

Raw JSON: [detector.json](../../apps/web/.impeccable/critique/current-b/detector.json). Actual process exit: **0**, despite advisories being present. The engine completed, and the JSON was parsed; no second scan ran. The installed playbook describes exit 2 for findings, but this invocation's retained exit record is authoritative. There is no `apps/web/.impeccable/critique/ignore.md`; nothing was suppressed through an ignore list.

| Rule                      | Count | Severity |
| ------------------------- | ----: | -------- |
| `design-system-font-size` |    32 | advisory |
| `design-system-color`     |    11 | advisory |
| `design-system-radius`    |     2 | advisory |
| Total                     |    45 | advisory |

Files: `src/app/console/console.css` 3; `src/app/globals.css` 26; `src/components/home-hero.module.css` 14; `src/lib/demo-statement.ts` 2. No markup accessibility findings were emitted for `packages/ui/src`. That absence is not accessibility certification.

### Interpretation and false positives

- Nine of the ten hero color advisories point at earlier overridden declarations or unused `.frame .header::before` styling. Live normal-state hero actions use `--accent` and `--text-on-accent`; the light/dark computed values match the documented assignments. These are useful cleanup signals under the master's dead-override requirement, not nine simultaneous visible palette failures.
- The remaining hero color, `#c43d0c` in `.primary:hover`, is active and needs an actual state correction. With dark `--text-on-accent: #281b12`, its calculated contrast is **3.20:1**. The measured hero action type at 1280px is about 17px, below the large-text threshold. Normal-state dark contrast is 8.86:1; changing only the hover background creates the failure. This calculation uses the active source cascade and measured normal-state foreground. Hover itself was not emulated by an unsupported browser API.
- Several font advisories reflect the detector's narrower structured type-ramp interpretation: `DESIGN.md` prose explicitly records the 0.9375rem public button, 1.75rem narrow console title, and `clamp(3.2rem, 10vw, 5rem)` narrow hero display. Do not mechanically replace them just to erase advisories. Other literals, including console secondary headings and routing-story headings, remain legitimate token/documentation reconciliation candidates.
- `globals.css:141` is a 4px inline-code corner and `globals.css:1142` a 12px code-block corner. Both are implemented component styles absent from the frontmatter corner scale. They are small consistency gaps, not evidence that enclosing every paragraph in cards remains a problem.
- The two `demo-statement.ts:28` findings belong to a passive downloaded HTML statement: a 36px title and print-only black notice text. Its values are escaped and the document is never mounted into the app. A print contrast choice should not be treated as an interactive dark-theme palette defect.

The complete finding location table follows at the end; the raw file retains rule names, descriptions, snippets, values, import attribution, and severity.

## Actual browser scope

One fresh hidden IAB tab was created only after Assessment A released browser ownership. It was never reused from A. Native viewport screenshots were retained; no additional full-page capture attempt was made because that path was already identified as unreliable by the coordinator. Browser evaluation is documented as **read-only**. No mutable script-injection API was available, so the title/script mutation preflight, `detect.js` injection, live detector overlay, and live-server startup were skipped. No user-visible overlay or `[Human]` presentation is claimed. Browser fallback evidence is native screenshots, accessibility trees, DOM measurements, source inspection, and console logs.

The Windows viewport override maps approximately 1.25 physical pixels to one CSS pixel. Requested overrides 400×1000, 488×1055, 960×1125, 1600×1125, and 1800×1125 produced measured widths **320, 390, 768, 1280, and 1440 CSS px**, respectively. The page's scrollbar explains the usual 12px difference between viewport width and document width.

The pass inspected 50 concrete current page destinations, plus the private-doc 404 and representative states:

| Family           | Destinations                                                                                                                                                                                                         | Runtime coverage                                                                                                                 |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| Landing          | `/`                                                                                                                                                                                                                  | 1280 light/dark, 390 dark, 1440 light; native scroll measurements and still narrow scene                                         |
| Public/read/auth | `/product`, `/models`, `/self-host`, `/setup`, `/trust`, `/support`, `/status`, `/changelog`, `/legal/privacy`, `/legal/terms`, `/signin`, `/signup`                                                                 | All at 390 dark; product/signin representative desktop light; local recovery phase without submission                            |
| Docs hubs        | `/docs`, `/docs/reference`                                                                                                                                                                                           | 390 dark; search and documentation disclosure interaction                                                                        |
| Articles         | getting-started; concepts/routing, policies, model-profiles, activity-and-cost, idempotency-and-streaming, mock-billing; guides/quickstart-python, quickstart-typescript, recipes, troubleshooting; reference/errors | All 12 current public articles at 320 dark; Python at 768/1280 light; fragment target checks and code overflow measurements      |
| Console          | Overview, applications, keys, connections, models, policies, tools, routes, playground, requests, request detail, usage, billing, team, support, ticket detail, settings                                             | All 17 at 320 dark with populated synthetic data; nine representative desktop light destinations and request detail desktop dark |
| Platform         | Overview, registration, flags, budget, support, ticket detail                                                                                                                                                        | All six at 320 dark; flags and ticket detail representative desktop light                                                        |
| States           | Empty workspace and models; unavailable settings; viewer keys; denied platform entry; `/docs/internal/notes`                                                                                                         | Screenshots/AX retained; no real authentication or mutation performed                                                            |

The current tree has **12 public articles**, including the newer model-profiles article; the master's historical count of 11 does not warrant removing it. Internal notes returned the ordinary 404 recovery surface and did not appear in the documentation navigation observed here.

Raw browser measurements: [routes-runtime.json](../../apps/web/.impeccable/critique/current-b/routes-runtime.json) (63 route observations), [runtime-observations.json](../../apps/web/.impeccable/critique/current-b/runtime-observations.json), and per-route `*-ax.txt` files. [browser-console.json](../../apps/web/.impeccable/critique/current-b/browser-console.json) contains zero captured warn/error entries for this tab. No browser detector-console findings exist because injection did not occur.

## Concrete findings and master-brief gaps

1. **P2 — Collapsed console and platform menus collide with the wordmark at 320px.** Screenshots show “HeimdallWorkspace menu” and the platform equivalent occupying the same visual space. `console.css:365–374` uses `minmax(0, 1fr) auto`, allowing the brand column to shrink below its nonshrinking SVG/text contents. Opening the menu moves it into a full row and removes the collision. Preserve that safe wrapping behavior for the collapsed state too. This fails RD008's narrow-shell clarity; it affects every protected page in this width class.
2. **P2 — API-key application selection creates page-level horizontal overflow at 320px.** On `/console/keys`, `document.documentElement.scrollWidth` was **342px** against a **320px** viewport. The application `<select>` at `keys/page.tsx:115` has intrinsic width 321.6px and a right edge of 341.6px. It is a direct child of the inline form, outside the `.heimdall-field` control rules. Bound and style the selector consistently with other controls; do not hide the overflow. The keys table's separate scrolling is intentional and is not the cause.
3. **P2 — Hero hover color breaks dark-theme text contrast.** Active `home-hero.module.css:256–257` uses one literal hover orange while dark text remains `#281b12`, producing 3.20:1. Use a theme-aware hover state that preserves the action's accessible foreground/background pairing. The detector catches the undocumented literal; source/runtime evidence explains its user impact.
4. **P2 — Platform denial is presented as another sign-in request.** The denied fixture supplies a valid customer session but refuses the operator probe. `/admin` redirected to `/signin?returnTo=/admin`, with no permission explanation. `operator-session.ts:42` collapses every non-OK authority probe into null and `:55` redirects all nulls. Distinguish unauthenticated, forbidden, and unavailable states using the existing response status; preserve the server authorization guard. This violates the master's permission/recovery presentation requirement and can send a signed-in ordinary member through a repeated login loop. The screenshot is evidence of presentation under a synthetic 403, not real authorization verification.
5. **P2, source-supported — Request-detail return links discard context.** `console/requests/[requestId]/page.tsx:160` returns to `/console/requests` without workspace or list filters. The one-workspace visual fixture cannot prove a cross-workspace failure, but the link construction clearly does not preserve the accepted context contract. Correct the frontend navigation and verify two workspaces plus filters independently.

Additional evidence-backed opportunities:

- The homepage is a genuine raster sculpture with two native scroll effects, not a live 3D scene: there are zero canvas elements. At scroll 720px the plate reached `translateY(-25.36px) scale(0.97)`; at 1440px the routing trace dash offset changed from 380px to 275.862px. The narrative is real, but it only moves the whole plate slightly and draws one branch while four stages remain prose. The master's request/candidate/tool/response cause-and-effect ambition could be stronger with a deterministic stage-driven explanation, preserving the still scene and avoiding provider calls. The product page currently contains text sections only, with no corresponding optical narrative.
- The playground truthfully warns about live charges and requires explicit submission. Its two similar invoke/stream forms ask users for keys and policy references independently, with no visible first-success readiness path in the captured viewport. Bring the configured application/readiness context and explicit execution mode into one coherent task flow without inventing server features.
- Desktop workspace navigation exposes 15 equally weighted destinations. Mobile disclosure contains the same list in two columns. Task groups and an explicit current destination in the collapsed summary would reduce the recognition burden while preserving every destination.
- Viewer keys still render an enabled “Create key” form. No form was submitted. The server remains the authority; the presentation should explain the viewer's allowed actions instead of offering a known role-inappropriate path and waiting for failure.
- `packages/ui/src/forms.tsx` destructures `required` in `Input`, `Textarea`, and `Select`, then only forwards `aria-required`; native HTML `required` is omitted. Current reviewed page forms generally use their own native required controls, so this is a shared-primitive source defect, not an observed failure of those page forms. Preserve native constraint semantics when these primitives are consumed and verify meaningfully.

## What the evidence supports

- Warm neutral/orange/violet roles and distinct Playfair/Biryani reading modes are visible across public, docs, auth, console, and admin. Theme choice persisted across those routes, with a well-integrated dark still artwork rather than a mismatched opaque picture.
- All inspected docs articles have one H1 and their local fragment links resolve. Code overflowing its narrow region remains inside `overflow-x: auto`; page-level widths remain bounded. Search produced relevant idempotency results and a real heading fragment destination. Opening/closing native docs and workspace disclosures worked. The first role-based locator attempt did not match a native summary; the fresh DOM snapshot exposed it as generic, and its visible text locator succeeded.
- A keyboard Tab exposed a visible violet skip-link outline, and Enter navigated to `#main`. This is a limited browser focus check, not a complete keyboard-only or screen-reader audit. Copying the Bash installation snippet displayed “Copied” and announced “Code copied to clipboard.” Recovery moved focus to its heading and truthfully described development log code delivery.
- Unknown model values remain dashes with explanation, synthetic profiles remain unavailable, interrupted request cost says “uncertain — may have been charged,” and demo billing states that no real funding is provided. Unavailable settings show error text instead of editable invented defaults. Recovery would be more actionable with local retry controls instead of repeated “Reload” instructions.

## Evidence and run notes

Screenshots are retained under `apps/web/.impeccable/critique/current-b/` (33 viewport frames). Useful entry points:

- [Home desktop light](../../apps/web/.impeccable/critique/current-b/home-desktop-light.png), [desktop dark](../../apps/web/.impeccable/critique/current-b/home-desktop-dark.png), [scroll story](../../apps/web/.impeccable/critique/current-b/home-desktop-scroll-story.png), [mobile dark](../../apps/web/.impeccable/critique/current-b/home-mobile-dark.png).
- [320px console collision](../../apps/web/.impeccable/critique/current-b/console-320-dark.png), [platform collision](../../apps/web/.impeccable/critique/current-b/admin_flags-320-dark.png), [keys overflow](../../apps/web/.impeccable/critique/current-b/console-keys-320-overflow-dark.png), [expanded menu](../../apps/web/.impeccable/critique/current-b/console-menu-320-dark.png).
- [Docs desktop](../../apps/web/.impeccable/critique/current-b/docs_guides_quickstart-python-desktop-light.png), [docs 320px](../../apps/web/.impeccable/critique/current-b/docs-python-320-dark.png), [signin desktop](../../apps/web/.impeccable/critique/current-b/signin-desktop-light.png), [signin mobile](../../apps/web/.impeccable/critique/current-b/signin-mobile-dark.png).
- [Playground](../../apps/web/.impeccable/critique/current-b/console_playground-desktop-light.png), [models](../../apps/web/.impeccable/critique/current-b/console_models-desktop-light.png), [empty workspace](../../apps/web/.impeccable/critique/current-b/empty-console-desktop-light.png), [unavailable settings](../../apps/web/.impeccable/critique/current-b/error-console_settings-desktop-light.png), [denied admin redirects to signin](../../apps/web/.impeccable/critique/current-b/denied-admin-desktop-light.png).

Assessment independence: findings/counts stayed local until the coordinator sent `A_FINISHED`; browser ownership began only after `BROWSER_RELEASED`. No Assessment A or previous review report was read. No UI code was edited. The existing preview/fixture processes were not stopped or replaced. No form that would invoke authentication, mutation, inference, financial simulation, support delivery, or deletion was submitted. The fixture refuses protected writes with 501 and recognizes only a harmless nonpersistent local marker.

Cleanup: own browser tab closed; temporary viewport override reset; light theme restored; no live server or injected script existed to stop/remove. Existing runtime binaries belong to the coordinator and were left intact. Raw scan, screenshots, AX files, and measurements are deliberately retained evidence, not abandoned temporary artifacts. The visual marker remains the populated local fixture mode; it is not a credential or real account.

Limits: no Lighthouse result, assistive-technology output, actual 200% zoom, touch-hardware check, low-power/network-loss run, real auth/provider/permission lifecycle, stream terminal-state execution, or live reduced-motion/system-preference emulation is claimed. Reduced-motion and unsupported timeline fallback were inspected in source; the narrow static scene was observed. Global loading/error-boundary source was in scope but not forced at runtime. The single source detector scan covers imported CSS and literal generated markup; it cannot prove the cascade, functional semantics, or master-brief fulfillment.

Questions skipped: this is the independent evidence subreport; the parent handles synthesis and user follow-up under the user's authorized implementation request.

## Complete detector locations
