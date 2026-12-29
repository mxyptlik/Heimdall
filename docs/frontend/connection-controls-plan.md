# Model-tree and provider/connection controls plan

Written 2026-12-25. This is a design and prototype deliverable for the frontend web app. It adds standalone components, fixture data, tests and this plan only. It does not change existing pages, routes, API clients, server actions or the shell, and it does not wire the Python backend.

The prototype lives in:

- `apps/web/src/lib/connection-controls.ts` — shared types, constants, fixture data, tree building, validation and summary helpers.
- `apps/web/src/components/workspace/tri-checkbox.tsx` — native tri-state checkbox.
- `apps/web/src/components/workspace/model-tree.tsx` — model mode and maker → family → model tree.
- `apps/web/src/components/workspace/provider-controls.tsx` — provider/connection mode, allowlist, per-connection controls and sticky conversations.
- `apps/web/src/components/workspace/connection-controls-prototype.tsx` — fixture-backed composition with a live policy summary and JSON preview.
- `apps/web/test/connection-controls.test.tsx` — 12 component tests.

## Purpose

People need to choose two separable things with full optionality:

1. **Which models may be used** — any model, an allowlist, one exact model, or a closed set.
2. **Where models may run** — any enabled connection, a preferred connection, or only chosen providers/connections.

The two policies are independent. A person may allow many models on one provider, or pin one model while letting Heimdall choose its connection. Every restriction is reversible, and an invalid restriction never silently falls back to the permissive setting.

## Where the controls would live

| Surface           | Existing place                                                                                                                                      | What lives there                                                                                                                                                                                                                              | Prototype component                    |
| ----------------- | --------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------- |
| Models page       | `/workspaces/[workspaceId]/models` (`apps/web/src/app/workspaces/[workspaceId]/models/page.tsx`, `RoutingForm`)                                     | Model policy: `Auto`, `Only these models`, `Stick to one model`, `Stick to this set`; maker/family/model tree; exact pin.                                                                                                                     | `ModelTree`                            |
| Connections page  | Future page backed by `/v1/workspaces/{workspace}/connections` (`apps/api/src/heimdall_api/connection_routes.py`, migration `0016_connections.sql`) | Connection policy: `Let Heimdall choose`, `Prefer this connection`, `Only use these connections`; provider groups; per-connection `enabled` and `auto_switch`; sticky conversation toggle; plan/paid badges and the paid auto-switch wording. | `ProviderControls`                     |
| API key overrides | Existing key dialogs/forms and `keySettings` in `apps/web/src/lib/workspace-actions.ts`                                                             | The key's `models` list can narrow the workspace allowlist further. It can never widen it or change providers/connections.                                                                                                                    | Not changed in this task; rules below. |

The composed prototype (`ConnectionControlsPrototype`) is intentionally not attached to a route. It composes both controls with `FIXTURE_MODELS`, `FIXTURE_PROVIDERS` and `FIXTURE_CONNECTIONS`, and renders a live summary plus the flattened JSON policy.

## Defaults and optionality

| Setting                     | Default                        | Optionality and effect                                                                                                                                                                                                                    |
| --------------------------- | ------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `model_mode`                | `auto`                         | Any allowed model. All four modes are always available; switching modes preserves `models` and `pinned_model` rather than clearing them. `Auto` hides the tree but keeps the saved selection.                                             |
| `models`                    | `[]`                           | Used by `only` and `set`. Empty is allowed only in `auto` (and ignored in `one`); `only`/`set` require at least one and show an inline error instead of switching to `Auto`.                                                              |
| `pinned_model`              | `null`                         | Exact model id for `one`. Required in `one`; not inferred from `models`.                                                                                                                                                                  |
| `provider_mode`             | `auto` (`Let Heimdall choose`) | `prefer` and `only` are always available. `prefer` requires a preferred connection; `only` requires at least one effective allowed connection. Switching back to `auto` keeps the previous selection stored without constraining routing. |
| `allowed_providers`         | `[]`                           | Provider group ids that are allowed as a whole. Selecting `OpenCode` records `opencode` and all its current connections.                                                                                                                  |
| `allowed_connections`       | `[]`                           | Explicit connection ids. Effective allowlist is `allowed_connections ∪ all connections whose provider is in allowed_providers`.                                                                                                           |
| `preferred_connection`      | `null`                         | Soft preference used only in `prefer`. If that connection is turned off, Heimdall may use another enabled allowed connection and the UI explains it.                                                                                      |
| `sticky_connection`         | `true`                         | Keeps a conversation on the connection it started on while that connection can serve it, preserving cached context. Turning it off allows moving a conversation between connections.                                                      |
| `connections[].enabled`     | `true`                         | Immediate operational switch for one connection. A turned-off connection is skipped in every mode and marked `Turned off`.                                                                                                                |
| `connections[].auto_switch` | `true` on paid connections     | “When your plan runs out, carry on with this paid account.” Shown only for `paid: true` connections. When off, that connection is used only when the user names it. The spending cap always holds.                                        |

There is no lock-in: `Auto` and `Let Heimdall choose` are always one radio selection away, selections are kept rather than deleted when a mode changes, and no restriction is applied without the matching mode. Defaults match the 2026-12-24/25 decisions recorded in `docs/connection-routing.md` and migration `0016_connections.sql` (`auto_switch boolean NOT NULL DEFAULT true`, `enabled boolean NOT NULL DEFAULT true`).

### Required paid auto-switch wording

The exact wording is exported as `PAID_AUTO_SWITCH_WORDING` and rendered under every paid connection's auto-switch checkbox, verbatim:

> When your plan runs out, Heimdall carries on with this account, and you pay for what it uses. You can turn this off here or later in Settings.

It appears only for paid connections (`paid: true`), alongside `Carry on with this paid account when a plan runs out`. In the fixture, OpenCode Go is a plan connection and OpenCode Zen, OpenRouter and OpenAI are paid connections, so the OpenCode group shows the wording once (under OpenCode Zen).

## Model tree semantics

### Shape and tri-state behavior

A flat catalog entry is `{ id, name, maker, family }`. `buildModelTree(models)` preserves first-seen order and nests **maker (parent) → family (child parent) → model (child)**. For example:

- `Anthropic` → `Claude 4` → `Claude Sonnet 4`, `Claude Opus 4`
- `Anthropic` → `Claude 3.7` → `Claude 3.7 Sonnet`
- `OpenAI` → `GPT-5` → `GPT-5`, `GPT-5 mini`

Rules implemented in `ModelTree` and `buildModelTree`/`checkState`:

- A maker or family checkbox is **unchecked**, **checked (all current children selected)** or **mixed (some children selected)**. Mixed is exposed both with the native `input.indeterminate` property and `aria-checked="mixed"`.
- Checking a maker or family selects every child model in that group.
- Unchecking a maker or family deselects every child model in that group.
- Checking or unchecking a model updates its family and maker to checked, mixed or unchecked.
- Selection is stored as model **ids** in catalog order. Order is deterministic regardless of click order.
- Accessible names include the level (`Anthropic maker`, `Claude 4 family`) while visible text stays the plain group name. This disambiguates levels and avoids collisions such as a family and model sharing a display name. Models use their display name as the accessible name. The tree is a labelled group (`Model tree`) of nested native lists and checkboxes; native checkboxes provide Tab/Space behavior without inventing ARIA tree keyboard handlers.
- Search (optional, `searchable` default `true`) filters models by name, id, maker or family. Parent state counts the **full group**, not just filtered matches, and checking a parent while filtered selects all children of that group including filtered-out ones. The selected summary always counts and names all selected models, even while filtered.
- Selected summary: `Auto: any allowed model may be used.`, `Only these models (N): …`, `Stick to this set (N): …`, `Stuck to <name>.`, or `No model chosen yet.` Empty selections read `Only these models: none chosen yet.` / `Stick to this set: none chosen yet.`.

### The four model modes

| Mode                   | Value  | Meaning                                                                                                                                                                                                                       | Validation                                                                                                                                                       |
| ---------------------- | ------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Auto**               | `auto` | Any allowed model; Heimdall chooses what fits the work. Tree is hidden; `models`/`pinned_model` are preserved but do not restrict routing.                                                                                    | None.                                                                                                                                                            |
| **Only these models**  | `only` | Hard allowlist: Heimdall's candidate set is the selected models.                                                                                                                                                              | At least one model. Exact error: `Choose at least one model, or use Auto.`                                                                                       |
| **Stick to one model** | `one`  | Exact model pin: every request uses `pinned_model` (id, not display name). The UI offers a labelled `Model to stick to` select grouped by maker and says that if the model cannot serve, Heimdall stops instead of switching. | A pinned model that exists in the catalog. Exact errors: `Choose one model to stick to.` and `The model you chose is no longer available. Choose another model.` |
| **Stick to this set**  | `set`  | Closed-set restriction: Heimdall stays inside the selected models and never uses one outside the set, including on failure.                                                                                                   | At least one model. Same `Choose at least one model, or use Auto.` error.                                                                                        |

`only` and `set` both act as hard candidate filters. They are stored distinctly because `set` is the stronger no-substitution promise (useful for conversation-level locking and fail-closed behavior). A backend may initially share the candidate-filter implementation, but it must never expand a `set` to models outside the selection.

### Parent group expansion vs a dynamic selector

The prototype keeps the tree fully expanded and treats expansion as independent UI state, not selection state. Recommendation for the real Models page:

- For a small catalog, render the expanded maker/family/model tree as in the prototype.
- For large catalogs, use a dynamic selector: `/v1/catalog` already returns 50 models per page (`ModelList`), so render collapsed maker/family groups by default, expose a tri-state “select all in this group” checkbox, and keep selected ids in a compact summary. Search should query the server when the catalog exceeds one page.
- Do not infer selection from a partial page. If a group is only partly loaded, selecting the parent must either ask the server to resolve the full group or send an explicit group id with the server's exact id list; never silently select only the loaded 50.
- Keep unknown saved ids in the summary as `no longer available` until the user removes or replaces them, rather than dropping them silently.

## Provider/connection semantics

### Grouping

A **provider** is a brand/account family that groups one or more **connections**:

- `OpenCode` → `OpenCode Go` (`opencode-go`, plan), `OpenCode Zen` (`opencode-zen`, paid)
- `OpenRouter` → `OpenRouter`
- `OpenAI` → `OpenAI`

The provider group is only a grouping; routing always happens through a connection. Each connection row shows its label, `ending <last four characters>`, a `Paid` or `Plan` badge, and a `Turned off` badge when disabled. The real API must never send the credential to the browser; only the ending and metadata are shown (`connections.py`, `connection_routes.py`).

### The three provider modes

| Mode                           | Value    | Meaning                                                                                                                                                                                                                                                      | Validation                                                                                                        |
| ------------------------------ | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------- |
| **Let Heimdall choose**        | `auto`   | Any enabled connection may be used. Heimdall applies its normal order: named connection, same conversation, plan renewing soonest, cheapest paid-by-use (see `docs/connection-routing.md`).                                                                  | None.                                                                                                             |
| **Prefer this connection**     | `prefer` | Soft preference: try `preferred_connection` first; if it cannot serve, use another enabled allowed connection. Does not exclude other connections. If the preferred connection is turned off, a notice explains that another enabled connection may be used. | A preferred connection. Exact error: `Choose a connection to prefer, or let Heimdall choose.`                     |
| **Only use these connections** | `only`   | Hard allowlist: only effective allowed connections may be used. Provider checkboxes select all child connections; provider ids are recorded only while every child connection is selected.                                                                   | At least one effective allowed connection. Exact error: `Choose at least one connection, or let Heimdall choose.` |

**Hard allowlist vs soft preference/stick:**

- `only` removes every connection outside the allowlist from consideration, including for failover and auto-switch.
- `prefer` changes ordering only. If the preferred connection is busy, used up, disabled, unsupported or otherwise ineligible, Heimdall falls back to other enabled connections.
- The OpenCode-only example: in `only` mode, ticking the `OpenCode` provider checkbox ticks both `OpenCode Go` and `OpenCode Zen` and produces:

```json
{
  "provider_mode": "only",
  "allowed_providers": ["opencode"],
  "allowed_connections": ["conn_opencode_go", "conn_opencode_zen"]
}
```

Unticking `OpenCode Go` makes the provider checkbox mixed and records:

```json
{
  "provider_mode": "only",
  "allowed_providers": [],
  "allowed_connections": ["conn_opencode_zen"]
}
```

### API key restrictions narrow only

An API key's own `models` list is an **intersection**, never a union:

- Workspace `auto` + key `models: ["anthropic/claude-sonnet-4"]` → the key may use only Claude Sonnet 4.
- Workspace `only` `[A, B]` + key `[B, C]` → the key may use only `B`.
- Workspace `only` `[A]` + key `[B]` → the key may use nothing; never expand to `B`.
- Workspace `one` pinned `A` + key `[B]` → nothing; never override the pin.
- Empty key `models` (`[]`) means no extra key-level narrowing (existing key semantics), still subject to the workspace policy.

Keys cannot add providers or connections either; there is no key-level widening. The key's spending limit remains independent and also applies.

### Spending cap and failover always respect the allowlist

- The workspace and key spending caps hold in every mode, including `auto`, `prefer`, `only` and paid auto-switch.
- Failover is only to an eligible connection under the allowlist, for the same model, before answer bytes arrive and only when the first call certainly cost nothing (`choosing.py`). It never leaves the allowlist to find another connection.
- A paid connection with `auto_switch: false` is excluded unless the user names it, and even when named it must still be allowed and eligible. Turning auto-switch on never bypasses the allowlist or a cap.
- The exact paid auto-switch wording above does not promise fallback outside an allowlist: “When your plan runs out, Heimdall carries on with this account…” means this paid connection continues serving when the plan connection is exhausted, subject to the same allowlist and caps.

### Conversation sticky connection

`sticky_connection` defaults to `true`. When on, a conversation stays on the connection it started on while that connection can still serve it, preserving its cached context. When off, Heimdall may choose a different connection for later requests. Sticky behavior is an ordering convenience, never a bypass: a turned-off, disallowed, used-up or otherwise ineligible connection is never kept. Receipts should continue to record connection id, provider, reason, paid-by, and fallback.

### Per-connection enable and auto-switch

- `enabled` turns one connection off immediately for every policy. It stays visible in the list with `Turned off`; the allowlist selection is preserved so turning it back on restores the same policy. Effective routing skips it.
- `auto_switch` is shown only on paid connections. It starts on, matching migration 0016's default. Turning it off keeps the connection available when explicitly named but excludes it from automatic paid continuation. The exact wording is always shown beside the checkbox, even when off.
- Connection rows work in every provider mode, so per-connection settings are not hidden when `Let Heimdall choose` is selected.

## State/data shape recommendation for the backend

The prototype splits state into `ModelPolicy` and `ConnectionPolicy`; the composed prototype flattens them for the JSON preview. Recommended persisted shape:

```json
{
  "version": "2026-12-25T00:00:00Z",
  "model_mode": "only",
  "models": ["anthropic/claude-sonnet-4", "openai/gpt-5"],
  "pinned_model": null,
  "provider_mode": "only",
  "allowed_providers": ["opencode"],
  "allowed_connections": ["conn_opencode_go", "conn_opencode_zen"],
  "preferred_connection": null,
  "sticky_connection": true,
  "connections": [
    {
      "id": "conn_opencode_go",
      "provider": "opencode",
      "kind": "opencode-go",
      "label": "OpenCode Go",
      "ending": "42a1",
      "enabled": true,
      "auto_switch": true,
      "paid": false
    },
    {
      "id": "conn_opencode_zen",
      "provider": "opencode",
      "kind": "opencode-zen",
      "label": "OpenCode Zen",
      "ending": "9c04",
      "enabled": true,
      "auto_switch": true,
      "paid": true
    }
  ]
}
```

| Field                       | Type                               | Default      | Rule                                                                                                                                |
| --------------------------- | ---------------------------------- | ------------ | ----------------------------------------------------------------------------------------------------------------------------------- |
| `version`                   | string or null                     | server value | Optimistic concurrency guard, like existing `Routing.version`; reject stale saves rather than overwriting another person's change.  |
| `model_mode`                | `auto` \| `only` \| `one` \| `set` | `auto`       | Selects the model rule.                                                                                                             |
| `models`                    | string[]                           | `[]`         | Unique model ids in catalog order. Required non-empty for `only` and `set`. Preserved in `auto` and `one`.                          |
| `pinned_model`              | string or null                     | `null`       | Exact model id for `one`; must exist in the catalog. Preserved in other modes.                                                      |
| `provider_mode`             | `auto` \| `prefer` \| `only`       | `auto`       | Selects the connection rule.                                                                                                        |
| `allowed_providers`         | string[]                           | `[]`         | Provider group ids whose connections are allowed. Derived as providers for which every connection id is in the effective allowlist. |
| `allowed_connections`       | string[]                           | `[]`         | Explicit allowed connection ids. Effective allowlist is the union with provider-expanded ids.                                       |
| `preferred_connection`      | string or null                     | `null`       | Required for `prefer`; ignored in other modes but preserved.                                                                        |
| `sticky_connection`         | boolean                            | `true`       | Keep a conversation on one connection while it can serve.                                                                           |
| `connections[].enabled`     | boolean                            | `true`       | Immediate per-connection switch.                                                                                                    |
| `connections[].auto_switch` | boolean                            | `true`       | Paid connections only; automatic paid continuation when a plan runs out.                                                            |
| `connections[].paid`        | boolean                            | derived      | Read-only fact from provider/offer billing, never user-settable in this UI.                                                         |
| `connections[].ending`      | string                             | server value | Last four characters only; never the secret.                                                                                        |

### Validation and exact messages

Shared constants live in `apps/web/src/lib/connection-controls.ts`:

- `MODEL_ERRORS.needModels`: `Choose at least one model, or use Auto.`
- `MODEL_ERRORS.needPinned`: `Choose one model to stick to.`
- `MODEL_ERRORS.pinnedGone`: `The model you chose is no longer available. Choose another model.`
- `CONNECTION_ERRORS.needPreference`: `Choose a connection to prefer, or let Heimdall choose.`
- `CONNECTION_ERRORS.needConnections`: `Choose at least one connection, or let Heimdall choose.`
- `PAID_AUTO_SWITCH_WORDING`: `When your plan runs out, Heimdall carries on with this account, and you pay for what it uses. You can turn this off here or later in Settings.`
- `READ_ONLY_NOTE`: `Only an owner or admin can change these settings.`
- `PAID_PREFERENCE_OFF`: `The preferred connection is turned off. Heimdall will use another enabled connection when it can.`

UI contract: every validation message is shown in `role="alert"` next to the control, invalid input is kept, and invalid policy is never silently coerced to a permissive mode. Suggested API error envelope, compatible with the existing `{ error: { message } }` reader in `workspace-api.ts`:

```json
{
  "error": {
    "code": "INVALID_CONNECTION_POLICY",
    "message": "Choose at least one connection, or let Heimdall choose.",
    "fields": {
      "allowed_connections": "Choose at least one connection, or let Heimdall choose."
    }
  }
}
```

Unknown/removed items: keep existing routing warnings (`Routing.warnings`, `Routing.no_longer_available`) as the pattern. Report removed models/connections in a warning, do not silently widen to all providers/models, and keep a pin/selection visible as unavailable until the user replaces it. An `only` policy whose effective allowlist becomes empty must show `CONNECTION_ERRORS.needConnections` rather than falling back to `auto`.

### API and UI integration notes

- **Models policy:** extend the existing `Routing` type and `GET/PUT /v1/workspaces/{workspace}/routing` used by `workspace-api.ts` / `workspace-actions.ts:setRouting`. Keep `version`, `models_left`, `warnings` and `no_longer_available`. Add `model_mode` and `pinned_model`; keep `models` as the shared selected/allowlisted ids. `ModelTree` accepts `models`, controlled `value` or `defaultValue`, `onChange`, `searchable`, `readOnly` and `disabled`.
- **Connections policy:** use the existing `GET/POST/PATCH/DELETE /v1/workspaces/{workspace}/connections` routes and `0016_connections.sql` table for connection records (`enabled`, `auto_switch`, `position`; owner/admin writes, all members read). Add a workspace-level policy read/write (either a `/connections/policy` endpoint or fields on the routing endpoint). The browser must only ever see `ending`, never `credential`. `ProviderControls` accepts `providers`, `connections`, controlled `value`/`defaultValue`, `onChange`, controlled `connectionValue`/`onConnectionsChange`, `readOnly` and `disabled`.
- **Catalog:** `/v1/catalog` already returns `Model` with `id`, `name`, `maker` (and paginates 50 at a time). Add a stable `family` field if absent, and use ids for selection. For large catalogs, resolve parent-group selection server-side rather than relying on a single page.
- **Unavailable encryption:** when `HEIMDALL_CONNECTION_SECRET` is unset, the connection API can report `available: false`; the future page must show a clear unavailable state and keep existing policy read-only, not present an editable empty allowlist that would overwrite saved policy.
- **No route/shell changes in this task:** import the components directly into the future Models and Connections pages; existing tests and `pnpm --filter @heimdall/web lint` are the integration gate.

## Accessibility, responsive, motion and edge states

### Accessibility

- Mode choices are native radio inputs in fieldsets with legends: `Which models may Heimdall use?` and `Where may Heimdall run models?`; each radio has an exact accessible name (`Auto`, `Only these models`, `Stick to one model`, `Stick to this set`; `Let Heimdall choose`, `Prefer this connection`, `Only use these connections`) and a description connected by `aria-describedby`.
- The tree is a labelled group (`Model tree`) of nested lists and native checkboxes. Tri-state uses native `indeterminate` plus `aria-checked="mixed"`. Accessible names include level (`Anthropic maker`, `Claude 4 family`) and provider checkbox names include `provider` (`OpenCode provider`), preventing group/child collisions.
- Errors use `role="alert"`; summaries use `role="status"`. Every input has an id and label or `aria-label`. No positive `tabIndex` is used. Native Tab/Space/radio arrow keyboard behavior is preserved; tests cover keyboard toggling.
- Focus uses the existing violet `focus-ring` contract (3px outline), never color alone. Paid/plan/turned-off states have text badges, not color-only dots. The paid wording is plain text next to the checkbox.
- Read-only and disabled states disable every radio, checkbox, select and search field, show `Only an owner or admin can change these settings.` for `readOnly`, and keep all values readable.

### Responsive layout

- Reuses the existing console/workspace density: `.hd-app` max width 1040px with 640px padding reduction, `.hd-cards` single-column cards, flex-wrap connection headers, and the existing `.hd-badge`, `.hd-hint`, `.hd-error`, `.hd-notice`, `.hd-field`, `.hd-set` and `.hd-card` classes.
- No fixed pixel width above the smallest viewport is introduced; long model ids/connection labels can wrap, and tree indentation is compact (`pl-6`) so narrow screens do not require horizontal scrolling.

### Motion

- No new animation or transition is added. Any future expand/collapse or saving transition must use the existing motion tokens and respect `prefers-reduced-motion` (the app's global reduced-motion rule and `workspace.css` already gate transitions/animations).

### Empty, unknown and read-only states

- Empty catalog in a selection mode: `No models are available yet.` `Auto` remains available. Search with no result: `No model matches.`
- No providers: `No providers are connected yet. Connect an account to use models.` A provider with no connections: `No connections under this provider yet.`
- No connections while `Let Heimdall choose` is selected: the policy is valid but the future page should explain that requests cannot run until an account is connected; do not fabricate a connection.
- Unknown saved model in `only`/`set`: keep it in the selection summary/ids and report `no_longer_available`, rather than dropping it; `one` with a missing pinned model shows `The model you chose is no longer available. Choose another model.`
- Unknown/removed allowlisted connection: report a warning like the existing routing warnings, keep the saved value visible, and require an explicit re-save if the effective allowlist becomes empty. Never widen to all connections.
- Unknown preferred connection: validation asks `Choose a connection to prefer, or let Heimdall choose.` rather than silently using an unknown id. Disabled preferred connection: show `The preferred connection is turned off. Heimdall will use another enabled connection when it can.` and keep the preference stored.
- Viewer/read-only: every control disabled with `Only an owner or admin can change these settings.`; values and paid wording stay readable.
- `disabled` prop mirrors read-only locking for loading/unauthorized embedding; `ProviderControls`/`ModelTree` emit no change callbacks while locked.

## Tests and verification

New tests are in `apps/web/test/connection-controls.test.tsx` (12 tests):

1. Model tree tri-state maker/family selection, parent → children and child → parent updates, and minimum-one validation.
2. Switching between all four model modes preserves selections.
3. Exact model pin by id, exact pin validation message.
4. Search filtering with full-group tri-state, keyboard Space toggling, summary counting hidden selections.
5. Read-only model controls are disabled and remain readable.
6. Empty model list message.
7. Provider group `OpenCode provider` selects both OpenCode Go and OpenCode Zen; unchecking one makes the group mixed and removes `allowed_providers`; empty allowlist shows the minimum-one error.
8. Soft `Prefer this connection`, validation, and preserving the preferred connection across mode changes.
9. Exact paid auto-switch wording verbatim, paid-only rendering, per-connection enable/auto-switch changes, ending label and sticky toggle.
10. Read-only provider controls are disabled.
11. Empty provider list message.
12. Composed prototype live summary and JSON policy updates.

Commands run (from repository root):

```text
pnpm --filter @heimdall/web test
Test Files  22 passed (22)
     Tests  150 passed (150)

pnpm --filter @heimdall/web typecheck
$ tsc --noEmit
(exit 0)

pnpm --filter @heimdall/web lint
[warn] next-env.d.ts
[warn] public/docs-search.json
[warn] Code style issues found in 2 files. Run Prettier with --write to fix.
```

The two lint warnings are pre-existing generated files (`next-env.d.ts` and `public/docs-search.json`) at `apps/web`; the repository-root `.prettierignore` lists them, but `pnpm --filter @heimdall/web lint` runs from `apps/web` and does not pick up that root ignore file. All new files are formatted with Prettier. Workspace package outputs (`packages/docs/dist`, `packages/ui/dist`) had to be built locally (gitignored generated output) so the existing web tests can resolve `@heimdall/docs` and `@heimdall/ui`.

## Design decisions and gaps

- **Separate model and provider policy:** the two rules are independent and each has an always-available permissive default (`Auto`, `Let Heimdall choose`). Mode changes never delete selections.
- **Hard `only` vs closed `set`:** both restrict the candidate set today; `set` is stored separately as the stronger no-substitution promise. The backend can share candidate filtering initially but must not widen `set` on failure.
- **Full-group tri-state under search:** checking a parent affects all children of that group, including filtered-out ones, so the group count never lies. A future dynamic selector may need an explicit “select only visible” affordance instead of overloading the parent.
- **Connections stay visible in every mode:** per-connection enable and paid auto-switch are operational settings, not only allowlist inputs, so they are available even under `Let Heimdall choose`.
- **Standalone, props-driven prototypes:** no existing route, page, API client, action or shell file was edited; no backend wiring or persistence exists.
- **Not yet done:** real catalog/API wiring, server-side selection for paginated catalogs, parent-group collapse/expand persistence, a routed Connections page, browser/mobile visual checks, screen-reader walkthrough, and backend enforcement of the new fields. The unit tests use jsdom and synthetic fixture data; they do not prove live provider behavior or persistence.
