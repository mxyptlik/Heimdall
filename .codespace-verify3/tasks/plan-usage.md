You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs and security defects you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values. Work in the builder worktree given below. Read the builder's original task (included below), then inspect `git status --short`, `git diff`, and any new untracked files.

Verify three things:
1. Functionality/correctness: compare implementation with the builder task and `docs/connection-routing.md`; read code closely for edge cases and logic bugs; run the targeted test file(s), `ruff check` on changed files, `ruff format --check`, and strict mypy. Run extra Python probes if useful to try to break it; any confirmed bug must be fixed and covered by tests.
2. Security/safety: secrets/API keys never logged or returned; auth headers correct; URL/redirect safety; untrusted input validation; error classification conservative (ProviderRefused only when certainly unbilled); no unsafe defaults or data leakage; workspace isolation/roles where applicable.
3. Test quality: tests assert meaningful behaviour, cover failure and security cases, use stand-ins only (no live keys), and are not trivial/skipped.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally in the worktree, add or adjust tests that prove the fix, and rerun targeted tests, ruff, and mypy. Preserve the builder's intended work; do not rewrite unrelated code. Do not run container tests. Return verdict PASS or FAIL with exact file/line evidence, exact commands/results, every bug found, and every fix made (with files changed and post-fix test evidence).

Worktree: /workspaces/agent-plan-usage

Builder task and constraints:
You are one coding engineer on Heimdall, working in your own git worktree in the GitHub Codespace. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only your targeted tests and checks.

Repo layout: Python/FastAPI backend in `apps/api`. From `apps/api`, use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests. Run targeted tests with `.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider tests/<your file>.py`. Run `.venv/bin/ruff format <files>`, `.venv/bin/ruff check <files>`, and `.venv/bin/mypy <files>` (strict config). Keep edits focused on files listed in your task; if you must edit another file, make the smallest change and report it. Preserve unrelated work. Check official provider documentation with web search/fetch where available; do not guess provider behavior, and record assumptions.

In your final report state: files changed, exact test/ruff/mypy result lines, design choices, and gaps/blockers.

Task: plan usage and renewal tracking. Write ONLY:
- `apps/api/migrations/0017_plan_usage.sql`
- `apps/api/src/heimdall_api/plan_usage.py`
- `apps/api/tests/test_plan_usage.py`

Read first: `docs/connection-routing.md`, `connections.py`, `offer.py` (`Allowance`), `sources/opencode.py`, `refresh.py`, `offer_store.py`, `db.py`, sample migration conventions.

Implement plan usage/renewal state for workspace connections:
1. Pure model/helpers:
   - `PlanState` / `PlanSnapshot` dataclass: connection_id, provider, plan windows (e.g. 5-hour/weekly/monthly) with used/remaining/limit/unit and renewal times where known; `renews_at` may be None meaning unknown. Never invent a renewal time.
   - Growing retry/backoff when renewal is unknown or a limit error has no reset: start short and double to a cap; return `next_check_at` and an "unknown" state; tests with fake clock.
   - Error-based limit classification helpers for OpenAI/ChatGPT-style, Anthropic, OpenCode, OpenRouter error payloads/headers: extract retry-after when provider states it (e.g. Anthropic rate limit), mark limit reached without guessing reset when provider docs say not to infer.
2. Provider usage reading:
   - OpenCode Go: research current official docs for the usage/limits endpoint (5-hour/weekly/monthly share used and renewal time). Implement a pure parser for its response plus an async fetch helper using `httpx.AsyncClient`, Bearer key, and documented URL. If the live endpoint/path cannot be confirmed from docs or codespace evidence, implement the parser behind a clearly documented configurable URL and say what remains unverified; never guess silently. Note observed serving usage has `usage.opencode.allowance`, `usage.opencode.list_cost`, `billing_source`.
   - OpenRouter credits: research and parse current `/credits` (or documented endpoint) response with exact Decimal money; return remaining and renewal=None unless documented.
   - OpenAI/Anthropic: error/header based limit observations only; no guessed renewal time.
3. Storage: migration `0017_plan_usage.sql` adding a table for per-connection plan usage snapshots/observations (connection FK to core.connections with cascade), plus a small store with `record`, `get`, `for_workspace` and tests against `TEST_DATABASE_URL` (follow existing DB test patterns). Clear expired/used-up status when renews_at passes (a helper to compute effective availability at time t; renewal re-enables new conversations).
4. Do not edit shared files. Strict mypy, targeted tests, ruff. If DB tests need fixtures, follow `tests/test_preferences.py`.


Focus: renewal times never invented; unknown backoff grows/caps; OpenCode Go endpoint/shape matches official docs; OpenRouter credits exact Decimal; limit error parsing; migration FK/cascade and store transactions; renewal re-enables availability.
