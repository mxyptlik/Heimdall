You are one coding engineer on Heimdall in the GitHub Codespace, working in the frontend web app (`apps/web`, Next.js 16 + React 19 + TypeScript). Work only in your given worktree. Do not commit or push. Do not read `.env` or print secret values. Do not edit backend files (`apps/api`) unless your specific task says so (it does not).

Read `apps/web/AGENTS.md` and `apps/web/DESIGN.md` first, and check `node_modules/next/dist/docs/` for Next 16 conventions before changing pages/components. Follow existing patterns in `apps/web/src/components/workspace/**`, `apps/web/src/lib/workspace-api.ts`, `apps/web/src/lib/workspace-actions.ts`, and existing tests. Dependencies are installed in your worktree (`node_modules` present); from repo root use:
- `pnpm --filter @heimdall/web test`
- `pnpm --filter @heimdall/web typecheck`
- `pnpm --filter @heimdall/web lint`
(prettier is `lint`; format files you touch with `pnpm exec prettier --write <files>` if needed). Keep edits focused; preserve unrelated work. Final report: files changed, exact test/typecheck/lint result lines, design decisions, gaps.

Detailed plan â€” Task 6: Independent frontend tests/verification for the Connections UI/actions (run in the same worktree after Task 1).

Goal: independently verify and harden the Connections page, components, API types, and server actions built by Task 1. You may fix real testability/UI/action bugs you prove, but do not add new product features (no model/provider preference controls; that is Task 2). Keep changes focused; add regression tests.

Steps:
1. Read the Task 1 files: connections page, `components/workspace/connections.tsx` (and subcomponents), new types/fetch calls in `workspace-api.ts`, new server actions in `workspace-actions.ts`, shell nav, and Task 1 tests. Also read existing `workspaces.test.ts` and `workspace-screens.test.tsx` patterns.
2. Add an independent test suite (new `apps/web/test/connections-verification.test.tsx` and/or extend existing connections tests) covering gaps you find:
   - Server actions: `addConnection` POST `/v1/workspaces/{encoded}/connections` body exactly `{provider,label,api_key,auto_switch}` (including boolean types); `changeConnection` PATCH path encoded connection id and only expected fields; `removeConnection` DELETE and 204 handling; cookie + browser origin forwarding; `revalidatePath`; API error messages (400/409/503) surfaced without echo of key; no key in returned ActionState/logs/toast; unavailable/secret-safe behavior.
   - Component/page: list rendering (provider name, label, ending, Plan/Pay-as-you-go, enabled/disabled, plan usage known/unknown); empty state; `available === false` notice and hidden add controls; owner/admin controls visible vs developer/viewer read-only; add dialog fields/types/default auto_switch true; exact wording verbatim for paid auto-switch and absence for plan providers; rename/enable/disable/delete confirmations and success/error states; no key ever rendered after submit; dialog accessibility (labels, role=dialog, role=alert); keyboard interaction.
   - Navigation/route: Connections link present in shell for viewer and owner, `aria-current="page"` on Connections page; page uses `Shell` page="connections"; existing navigation tests still pass.
3. Run full `pnpm --filter @heimdall/web test`, `typecheck`, `lint`; if Task 1 left a failing/missing case, fix minimally in Task 1 files and report it. Report exact results, bugs found/fixed, files changed, remaining gaps.
