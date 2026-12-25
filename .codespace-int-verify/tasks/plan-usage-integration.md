You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs, security defects, omissions, and edge-case failures you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values.

Read the builder task included below, then inspect `git status --short`, `git diff`, and new untracked files. Verify:
1. Functionality and omissions against the builder task, `docs/connection-routing.md`, and existing APIs/tests; run targeted tests, ruff format/check, strict mypy, and extra probes to try to break it.
2. Security/safety: secrets never in logs/repr/decisions/receipts; auth/URL/redirect safety; validation; conservative error handling; workspace isolation/roles; spending cap/hold invariants.
3. Test quality: meaningful assertions, failure/security cases, no live keys, no skips.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally, add/adjust regression tests, and rerun targeted tests, ruff, mypy. Preserve intended work; do not rewrite unrelated files. Do not run container tests. Do not fix unrelated known failures from other worktrees unless your task owns that file. Report verdict PASS or FAIL with exact commands/results, bugs found, fixes made, files changed, and remaining gaps.

Worktree: /workspaces/agent-plan-usage-int

Builder task:
You are one coding engineer on Heimdall in the GitHub Codespace. Work only in your given worktree. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only targeted tests/checks. Use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy` from `apps/api`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests.

Base branch `feat/connection-routing` at commit `e679b24` already contains all builder and verifier work: provider adapters (`adapter_*.py`), registry placeholder (`adapters.py`), `costs.py`, `choosing.py`, `offer_matching.py`, `plan_usage.py`, migrations 0016-0018, connection stores/routes, receipts/usage attribution. Read the relevant files and existing tests before changing anything. Preserve unrelated work; make focused changes; add regression tests for every behavior and fix. Do not revert existing changes. Other integration agents work in parallel in other worktrees, so do not assume their changes exist yet; implement clean interfaces and document assumptions.

Run `.venv/bin/ruff format` on changed files, `.venv/bin/ruff check` on changed files, `.venv/bin/mypy` on changed source/test files, and targeted pytest. Final report: files changed, exact commands/results (tests, ruff, mypy), wiring/API added, gaps/blockers.

Task: plan usage integration (background fetching, renewal state, routes).

Primary files: new `apps/api/src/heimdall_api/plan_routes.py` or small additions to `app.py`/`books.py`/`connection_routes.py`; new `tests/test_plan_usage_integration.py`. Read `plan_usage.py`, `connection_routes.py`, `connections.py`, `app.py`, `books.py`, `migrations/0017_plan_usage.sql`, `tests/test_plan_usage.py`, `docs/connection-routing.md`.

Requirements:
1. Wire a safe background refresher for plan usage into the app lifespan (follow `keep_offers`/`keep_books` patterns in `books.py`; cancellable and awaited on shutdown; no orphan tasks; failure must not crash the server; no keys logged or returned). For enabled workspace connections where provider supports documented usage:
   - OpenCode Go: `fetch_opencode_go_usage`, decrypt key only via `ConnectionStore.secret_for`/`serving`, record snapshot with `PlanUsageStore`; parse 5-hour/weekly/monthly windows and renewal times.
   - OpenRouter: `fetch_openrouter_credits` where applicable (paid-by-use; snapshot records remaining/credits without inventing renewal).
   - Other providers: leave unknown/error-based; don't guess renewal.
   - Respect existing `HEIMDALL_OFFER_INTERVAL_S` or add a clear setting with default/cap consistent with config; tests should be able to disable background work (offer_interval_s=0 or equivalent).
2. Expose safe plan usage to people/frontends: add a read endpoint under `/v1/workspaces/{workspace}/connections` (e.g. `GET .../connections/usage` or include plan summary in list, without breaking existing shape) that returns per-connection plan windows, state, renewal times, unknown/next check, never keys/ciphertext. Any member can read; workspace isolation enforced; no-store.
3. Record limit observations from serving errors if feasible: provide helper/hook so a ProviderRefused 429/403/402 plan/rate-limit response can mark plan limited/unknown with next_check_at/backoff; if Calls wiring belongs to another task, expose a clean function and test it directly, document integration call site.
4. Tests: background refresh disabled/no-op without keys; mocked OpenCode Go/OpenRouter fetch -> stored snapshot -> API returns safe shape; renewal expiration re-enables; unknown renewal backoff; failure logs no key and continues; shutdown cancels; workspace isolation/roles. DB tests use `TEST_DATABASE_URL`.
5. ruff/mypy/targeted tests; avoid unrelated file rewrites.


Focus: background task cancellation/shutdown, key decryption not logged/returned, endpoint auth/roles/workspace isolation/no-store, no invented renewal times, backoff/unknown behavior, mocked provider fetches, failure resilience, no leaked secrets, tests.
