You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs and security defects you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values. Work in the builder worktree given below. Read the builder's original task (included below), then inspect `git status --short`, `git diff`, and any new untracked files.

Verify three things:
1. Functionality/correctness: compare implementation with the builder task and `docs/connection-routing.md`; read code closely for edge cases and logic bugs; run the targeted test file(s), `ruff check` on changed files, `ruff format --check`, and strict mypy. Run extra Python probes if useful to try to break it; any confirmed bug must be fixed and covered by tests.
2. Security/safety: secrets/API keys never logged or returned; auth headers correct; URL/redirect safety; untrusted input validation; error classification conservative (ProviderRefused only when certainly unbilled); no unsafe defaults or data leakage; workspace isolation/roles where applicable.
3. Test quality: tests assert meaningful behaviour, cover failure and security cases, use stand-ins only (no live keys), and are not trivial/skipped.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally in the worktree, add or adjust tests that prove the fix, and rerun targeted tests, ruff, and mypy. Preserve the builder's intended work; do not rewrite unrelated code. Do not run container tests. Return verdict PASS or FAIL with exact file/line evidence, exact commands/results, every bug found, and every fix made (with files changed and post-fix test evidence).

Worktree: /workspaces/agent-connection-routes-refresh

Builder task and constraints:
You are one coding engineer on Heimdall, working in your own git worktree in the GitHub Codespace. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only your targeted tests and checks.

Repo layout: Python/FastAPI backend in `apps/api`. From `apps/api`, use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests. Run targeted tests with `.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider tests/<your file>.py`. Run `.venv/bin/ruff format <files>`, `.venv/bin/ruff check <files>`, and `.venv/bin/mypy <files>` (strict config). Keep edits focused on files listed in your task; if you must edit another file, make the smallest change and report it. Preserve unrelated work. Check official provider documentation with web search/fetch where available; do not guess provider behavior, and record assumptions.

In your final report state: files changed, exact test/ruff/mypy result lines, design choices, and gaps/blockers.

Task: connection routes/store + keyed refresh verification and fixes. Own these files:
- `apps/api/tests/test_connections.py` (new)
- `apps/api/tests/test_keyed_refresh.py` (new)
You may also make small bug fixes in:
- `apps/api/src/heimdall_api/connections.py`
- `apps/api/src/heimdall_api/connection_routes.py`
- `apps/api/src/heimdall_api/refresh.py`
- `apps/api/src/heimdall_api/config.py`
- `apps/api/src/heimdall_api/app.py`
Only if a failing test proves a bug; keep fixes minimal and report them.

Read first: `connections.py`, `connection_routes.py`, `migrations/0016_connections.sql`, `people.py`, `tests/test_preferences.py`, `tests/conftest.py`, `refresh.py`, `sources/__init__.py`, `sources/anthropic.py`, `sources/openai.py`, `sources/google.py`, `tests/test_refresh.py`.

Write thorough tests:
1. Connection store/routes (DB-backed against TEST_DATABASE_URL; follow people/sign-in test patterns in `tests/test_preferences.py` and `tests/conftest.py`):
   - create requires owner/admin; any member can list; non-member/other workspace cannot see/change/delete; connection/provider metadata returned; API key never appears in response or list; ciphertext is encrypted at rest (read raw `credential` from DB and assert it is not the key and decrypts only server-side); duplicate provider returns 409; invalid provider/key/label/auto_switch; delete/rename/enable/disable; 503 `CONNECTIONS_UNAVAILABLE` when secret absent; missing secret config validation (min 32 chars); provider list includes all providers including google-ai-studio; disabled connections excluded from `serving`; listed order by position.
   - Ensure no secret values in error messages/log output.
2. Keyed refresh:
   - Refresher sends `Authorization: Bearer` for openai, `x-api-key` + `anthropic-version` for anthropic, `x-goog-api-key` (and header style chosen in refresh.py) for google-ai-studio; no auth header for public sources; missing key yields a failed reading without crash; keys never logged; redirects preserve safety (no cross-host key leak if redirects are followed? check existing download policy).
   - Test OpenAI source through `Refresher` using MockTransport, plus missing-key behavior and `app` source gating if feasible.
Run targeted tests, ruff, mypy. Do not run container tests.


Focus: owner/admin-only writes vs member reads; workspace isolation; API key never returned/logged; ciphertext encrypted at rest; 503 when secret absent; duplicate 409; validation; disabled excluded; keyed auth headers; missing-key failure; no cross-host key forwarding on redirect; app source gating.
