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
