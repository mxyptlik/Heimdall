You are one coding engineer on Heimdall in the GitHub Codespace, working in the frontend web app (`apps/web`, Next.js 16 + React 19 + TypeScript). Work only in your given worktree. Do not commit or push. Do not read `.env` or print secret values. Do not edit backend files (`apps/api`) unless your specific task says so (it does not).

Read `apps/web/AGENTS.md` and `apps/web/DESIGN.md` first, and check `node_modules/next/dist/docs/` for Next 16 conventions before changing pages/components. Follow existing patterns in `apps/web/src/components/workspace/**`, `apps/web/src/lib/workspace-api.ts`, `apps/web/src/lib/workspace-actions.ts`, and existing tests. Dependencies are installed in your worktree (`node_modules` present); from repo root use:
- `pnpm --filter @heimdall/web test`
- `pnpm --filter @heimdall/web typecheck`
- `pnpm --filter @heimdall/web lint`
(prettier is `lint`; format files you touch with `pnpm exec prettier --write <files>` if needed). Keep edits focused; preserve unrelated work. Final report: files changed, exact test/typecheck/lint result lines, design decisions, gaps.

Detailed plan â€” Task 2: Frontend UX design/prototype for model-tree selection and provider/connection controls.

Goal: design and prototype, with full optionality, how people choose:
- what models may be used: **Auto** / **Only these models** / **Stick to one model** / **Stick to this set**; parent/child tree selection (maker â†’ family â†’ model)
- where models may run: **Let Heimdall choose** / **Prefer or stick to this provider/connection** / **Only use these providers/connections** (e.g. â€œOnly OpenCodeâ€)
- per-connection enable/auto-switch optionality and the required paid auto-switch wording.

Constraints: write ONLY new files; do not edit existing pages/routes/API/actions/shell. This is a design/prototype deliverable that the later backend/frontend wiring will consume.

Deliverables:
1. New design doc `docs/frontend/connection-controls-plan.md` covering:
   - purpose, where controls would live (Models page model policy + Connections page connection policy + API key overrides), and explicit defaults/optionality (Auto/all models allowed; Let Heimdall choose; auto-switch ON per paid connection; no lock-in).
   - model tree semantics: maker parent â†’ family child parent â†’ model child; tri-state checkboxes; checking parent selects all current children; unchecking child updates parent; â€œOnly these modelsâ€ requires at least one; â€œStick to one modelâ€ exact model pin; â€œStick to this setâ€ restricts router to selected set; note parent group expansion vs dynamic selector recommendation.
   - provider/connection semantics: provider grouping example OpenCode = OpenCode Go + OpenCode Zen; connections under provider; hard allowlist vs soft preference/stick; API key restrictions narrow only; spending cap and failover always respect allowlist; conversation sticky connection; OpenCode-only example.
   - state/data shape recommendation in JSON for backend later (e.g. model_mode, models, pinned_model, provider_mode, allowed_providers, allowed_connections, preferred_connection, sticky_connection, auto_switch handled per connection), validation/error messages, and API/UI integration notes.
   - accessibility/responsive/motion notes and empty/unknown/read-only states; exact paid auto-switch wording.
2. New prototype components (client, props-driven, fixture defaults, no route changes), e.g.:
   - `apps/web/src/components/workspace/model-tree.tsx` â€” accessible tri-state tree (maker/family/model), selected summary, search optional, works controlled/uncontrolled; â€œAuto / Only these models / Stick to one model / Stick to this setâ€ mode UI with clear optionality and helper text.
   - `apps/web/src/components/workspace/provider-controls.tsx` â€” provider/connection mode radios (â€œLet Heimdall chooseâ€, â€œPrefer this connectionâ€, â€œOnly use these connectionsâ€), provider groups with children (OpenCode example), connection rows with label/ending/enabled/paid badge, exact auto-switch checkbox/wording for paid connections, sticky conversation toggle with plain explanation.
   - optional `connection-controls-prototype.tsx` composing both with fixture data and a live summary of the resulting policy; keep all new files standalone and importable by future page (do not edit shell/page/API/actions).
3. New tests `apps/web/test/connection-controls.test.tsx`: tri-state parent/child selection and minimum-one validation; switching model modes; exact model pin; provider group â€œOnly OpenCodeâ€ selects both Go+Zen; prefer/stick mode; per-connection enable/auto-switch control; exact wording asserted verbatim; accessible names/roles/keyboard; read-only/disabled states.
4. Run `pnpm --filter @heimdall/web test`, `typecheck`, `lint` and format new files. Do not wire backend or edit existing components. Report files, tests, and how the state shape maps to future backend work.
