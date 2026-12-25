You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs, security defects, omissions, and edge-case failures you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values.

Read the builder task included below, then inspect `git status --short`, `git diff`, and new untracked files. Verify:
1. Functionality and omissions against the builder task, `docs/connection-routing.md`, and existing APIs/tests; run targeted tests, ruff format/check, strict mypy, and extra probes to try to break it.
2. Security/safety: secrets never in logs/repr/decisions/receipts; auth/URL/redirect safety; validation; conservative error handling; workspace isolation/roles; spending cap/hold invariants.
3. Test quality: meaningful assertions, failure/security cases, no live keys, no skips.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally, add/adjust regression tests, and rerun targeted tests, ruff, mypy. Preserve intended work; do not rewrite unrelated files. Do not run container tests. Do not fix unrelated known failures from other worktrees unless your task owns that file. Report verdict PASS or FAIL with exact commands/results, bugs found, fixes made, files changed, and remaining gaps.

Worktree: /workspaces/agent-adapter-registry

Builder task:
You are one coding engineer on Heimdall in the GitHub Codespace. Work only in your given worktree. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only targeted tests/checks. Use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy` from `apps/api`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests.

Base branch `feat/connection-routing` at commit `e679b24` already contains all builder and verifier work: provider adapters (`adapter_*.py`), registry placeholder (`adapters.py`), `costs.py`, `choosing.py`, `offer_matching.py`, `plan_usage.py`, migrations 0016-0018, connection stores/routes, receipts/usage attribution. Read the relevant files and existing tests before changing anything. Preserve unrelated work; make focused changes; add regression tests for every behavior and fix. Do not revert existing changes. Other integration agents work in parallel in other worktrees, so do not assume their changes exist yet; implement clean interfaces and document assumptions.

Run `.venv/bin/ruff format` on changed files, `.venv/bin/ruff check` on changed files, `.venv/bin/mypy` on changed source/test files, and targeted pytest. Final report: files changed, exact commands/results (tests, ruff, mypy), wiring/API added, gaps/blockers.

Task: adapter registry and dispatch integration.

Own: `apps/api/src/heimdall_api/adapters.py` and new `apps/api/tests/test_adapter_registry.py`. You may fix `adapter_*.py` only if a failing test proves a bug (report it).

Requirements:
- Wire every provider module (`adapter_openrouter`, `adapter_openai`, `adapter_anthropic`, `adapter_google`, `adapter_opencode_go`, `adapter_opencode_zen`, `adapter_vercel`) into a provider-to-factory registry in `adapters.py`. Keep `Route` and `route_for` APIs compatible.
- `adapter_for(client, route, idle_timeout_s)` must return the concrete adapter for `route.provider`; unsupported provider fails through `provider_of`/`ApiError` (or documented clean error), never silently falls back to OpenRouter.
- `Route.api_key` must be `field(repr=False)` so keys never appear in `repr()`/logs; add a test asserting the secret is absent from `repr(route)` and exception strings.
- `route_for` should default `base_url` from `connections.BY_ID` provider metadata (`connections.provider_of`); pass through `connection_id`, `session`, custom base URL; never log the key.
- Add tests dispatching all seven provider IDs and asserting concrete classes, auth-relevant fields, session passing for OpenCode, custom base URLs, unsupported provider error, and secret-safe repr.
- Run all `tests/test_adapter_*.py` plus new registry test; ruff/mypy clean. Do not edit calls.py/app.py in this task.


Focus: every provider dispatch returns correct concrete adapter; no silent OpenRouter fallback; Route.api_key repr-safe; route_for default/override base URLs, connection_id/session; unsupported provider error; no secret leakage; all adapter tests still pass.
