You are one coding engineer on Heimdall in the GitHub Codespace, working in the frontend web app (`apps/web`, Next.js 16 + React 19 + TypeScript). Work only in your given worktree. Do not commit or push. Do not read `.env` or print secret values. Do not edit backend files (`apps/api`) unless your specific task says so (it does not).

Read `apps/web/AGENTS.md` and `apps/web/DESIGN.md` first, and check `node_modules/next/dist/docs/` for Next 16 conventions before changing pages/components. Follow existing patterns in `apps/web/src/components/workspace/**`, `apps/web/src/lib/workspace-api.ts`, `apps/web/src/lib/workspace-actions.ts`, and existing tests. Dependencies are installed in your worktree (`node_modules` present); from repo root use:
- `pnpm --filter @heimdall/web test`
- `pnpm --filter @heimdall/web typecheck`
- `pnpm --filter @heimdall/web lint`
(prettier is `lint`; format files you touch with `pnpm exec prettier --write <files>` if needed). Keep edits focused; preserve unrelated work. Final report: files changed, exact test/typecheck/lint result lines, design decisions, gaps.

Detailed plan â€” Task 1: Frontend Connections page.

Goal: let workspace people see and manage the provider accounts connected to a workspace using the already-built API, with optionality clear and the required paid auto-switch wording.

Read first: `apps/web/src/components/workspace/shell.tsx`, `form-dialog.tsx`, `choices.tsx`, `key-dialogs.tsx`, `connect.tsx`, `apps/web/src/app/workspaces/[workspaceId]/keys/page.tsx` (quote/literal path as needed), `people/page.tsx`, `settings/page.tsx`, `workspace-api.ts`, `workspace-actions.ts`, `apps/web/test/workspaces.test.ts`, `workspace-screens.test.tsx`, `nav.test.tsx`.

Backend API contract (already built in `apps/api`, do not edit):
- `GET /v1/workspaces/{workspace}/connections` -> `{ connections: Connection[], providers: Provider[], available: boolean }` where Connection = `{id, provider, provider_name, description, paid_by: 'plan'|'use', label, ending, auto_switch, enabled, created_at}`; Provider = `{id, name, description, paid_by: 'plan'|'use', formats: string[]}`. Any member can read.
- `GET /v1/workspaces/{workspace}/connections/usage` -> `{ connections: (Connection & {supported: boolean, state, limit_reached, renews_at, resets_at, next_check_at, windows: [...], usage: {...}} )[] }`. Use this if helpful to show plan usage/renewal; never invent a renewal time â€” show `unknown` when null/unsupported.
- `POST /connections` body `{provider, label, api_key, auto_switch}` -> 201 Connection (owner/admin only). `PATCH /connections/{id}` body `{label?, enabled?, auto_switch?}` -> Connection. `DELETE /connections/{id}` -> 204. API keys are never returned.

Implementation steps:
1. Add `Connections` to `PAGES` in `shell.tsx` (e.g. `{ path: '/connections', name: 'Connections' }`, likely near API keys/Models); keep viewer hiding only `/keys` (connections are readable by all members).
2. Add new page `apps/web/src/app/workspaces/[workspaceId]/connections/page.tsx` following the exact server-page pattern (workspace lookup, `Shell` with `page="connections"`, `PageHead title="Connections"`, server `api` calls, error/unavailable handling). Fetch connections (and usage if implemented) server-side, pass props to a client component.
3. Add types/helpers in `workspace-api.ts`: `Connection`, `ConnectionProvider`, `ConnectionsData`, plan usage window/snapshot types, and exported fetch helpers if the page needs them. Keep `api` behavior unchanged.
4. Add server actions in `workspace-actions.ts`: `addConnection`, `changeConnection` (label/enabled/auto_switch), `removeConnection` (and small wrappers if useful, e.g. toggle). Follow `change<T>` pattern, trim strings, parse booleans, pass `api_key` only on POST, return safe `ActionState` messages, never include the key in result/toast, revalidate layout. Handle 409 duplicate provider / validation messages from the API.
5. Add client UI in `components/workspace/connections.tsx` (plus small subcomponents if helpful):
   - `PageHead` lede/help in plain language; add "Connect an account" button only for owner/admin when `available`; if `available === false` show a clear notice that connecting accounts is not set up on this server and hide add controls.
   - Empty state; list each connection with provider name, label, `â€¢â€¢â€¢â€¢{ending}`, Plan / Pay-as-you-go badge, enabled/disabled state, plan usage/renewal if present (show `unknown` when unknown/unsupported).
   - Owner/admin controls: rename dialog, enable/disable action, delete confirmation dialog (danger), auto-switch control for paid (`paid_by === 'use'`) connections. Non-managers (developer/viewer) see read-only list with a short explanation.
   - Add dialog: provider `<select>` from `providers` (disable already-connected providers), optional label (max 100), API key `<input type="password" required minLength={8} maxLength={1000} autoComplete="off" spellCheck={false}>`, never show the key again after submit; for paid providers show auto-switch checkbox, default checked. For plan providers hide the switch.
   - **Exact wording required whenever the auto-switch option is shown:** `When your plan runs out, Heimdall carries on with this account, and you pay for what it uses. You can turn this off here or later in Settings.` Use this verbatim (including punctuation). You may link "Settings" to `${home}/settings` if helpful, but the sentence text must remain exact and contiguous in rendered text. Add a test asserting it verbatim.
   - Use existing `FormDialog`/`Dialog`/`hd-*` patterns and dialog/toast behavior; keep forms accessible (labels, `role="alert"` errors, focus/labels).
6. Tests: add `apps/web/test/connections.test.tsx` (component behavior) and either extend `workspaces.test.ts` or add `apps/web/test/connections-actions.test.ts` for server actions. Cover: list rendering/badges/ending; unavailable notice; empty state; viewer/developer read-only vs owner/admin controls; add dialog fields, password field, default auto_switch true, exact wording and submit args; hidden switch for plan provider; rename/enable/disable/delete actions and error display; plan usage unknown vs known renewal; no secret in returned state/rendered UI; server action URL/method/body/cookie/origin/revalidate and API error passthrough.
7. Update any existing nav/route/screenshot test expectations that legitimately change. Run full `pnpm --filter @heimdall/web test`, `typecheck`, `lint`; fix failures. Do not touch backend or implement model/provider preference controls (Task 2).
