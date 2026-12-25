You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs, security defects, omissions, and edge-case failures you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values.

Read the builder task included below, then inspect `git status --short`, `git diff`, and new untracked files. Verify:
1. Functionality and omissions against the builder task, `docs/connection-routing.md`, and existing APIs/tests; run targeted tests, ruff format/check, strict mypy, and extra probes to try to break it.
2. Security/safety: secrets never in logs/repr/decisions/receipts; auth/URL/redirect safety; validation; conservative error handling; workspace isolation/roles; spending cap/hold invariants.
3. Test quality: meaningful assertions, failure/security cases, no live keys, no skips.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally, add/adjust regression tests, and rerun targeted tests, ruff, mypy. Preserve intended work; do not rewrite unrelated files. Do not run container tests. Do not fix unrelated known failures from other worktrees unless your task owns that file. Report verdict PASS or FAIL with exact commands/results, bugs found, fixes made, files changed, and remaining gaps.

Worktree: /workspaces/agent-database-leaving

Builder task:
You are one coding engineer on Heimdall in the GitHub Codespace. Work only in your given worktree. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only targeted tests/checks. Use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy` from `apps/api`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests.

Base branch `feat/connection-routing` at commit `e679b24` already contains all builder and verifier work: provider adapters (`adapter_*.py`), registry placeholder (`adapters.py`), `costs.py`, `choosing.py`, `offer_matching.py`, `plan_usage.py`, migrations 0016-0018, connection stores/routes, receipts/usage attribution. Read the relevant files and existing tests before changing anything. Preserve unrelated work; make focused changes; add regression tests for every behavior and fix. Do not revert existing changes. Other integration agents work in parallel in other worktrees, so do not assume their changes exist yet; implement clean interfaces and document assumptions.

Run `.venv/bin/ruff format` on changed files, `.venv/bin/ruff check` on changed files, `.venv/bin/mypy` on changed source/test files, and targeted pytest. Final report: files changed, exact commands/results (tests, ruff, mypy), wiring/API added, gaps/blockers.

Task: database cleanup/leaving fix for new connection tables.

Primary files: `apps/api/src/heimdall_api/leaving.py`, new/updated tests (`tests/test_leaving_connections.py` or existing `test_usage_and_leaving.py`). Do not edit migrations unless a missing FK action truly requires it; if so, report.

Context: migration `0016_connections.sql` added `core.connections` (workspace FK cascade, created_by -> accounts no ON DELETE), `0017_plan_usage.sql` references connections cascade, and `0018_attempt_connection.sql` adds snapshot columns to attempts. Current `leaving._ERASE` omits `core.connections`, causing existing leaving tests/DB deletes to fail or leave rows; account deletion may also fail due `created_by` FK.

Requirements:
1. Update workspace erase to delete new tables safely in dependency order (or rely on cascade only where safe/clear): outcomes -> attempts -> requests -> sessions -> tasks -> key events -> connections/plan_usage (cascade) -> api_keys -> preferences -> invitations -> members -> workspaces. Ensure attempts survive until connection deletion? Snapshot columns are not FKs, so delete connections before attempts or after; test both workspace deletion and account deletion with connections/plan_usage/attributed attempts existing.
2. Account deletion: handle `core.connections.created_by` referencing the account; decide/implement set null vs delete/transfer consistent with leaving semantics, and verify deleting a creator account doesn't fail or leak workspace access.
3. Ensure erasing a workspace removes encrypted credentials and plan usage with no orphan rows; existing deletion behavior for workspaces/accounts unchanged. Verify FK constraints let `core.workspaces` delete.
4. Tests against `TEST_DATABASE_URL`: workspace with connections (encrypted credential), plan_usage snapshot, attributed attempts, sessions/tasks/requests; delete workspace succeeds and all rows are gone; delete account that created connection succeeds and behavior is asserted; existing `test_usage_and_leaving.py` leaving tests pass (run targeted tests, ruff, mypy).


Focus: workspace erase deletes all new tables/credentials/plan usage/attributed attempts in safe order; account deletion FK handling; no orphan rows; existing deletion semantics preserved; DB tests pass.
