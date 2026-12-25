You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs and security defects you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values. Work in the builder worktree given below. Read the builder's original task (included below), then inspect `git status --short`, `git diff`, and any new untracked files.

Verify three things:
1. Functionality/correctness: compare implementation with the builder task and `docs/connection-routing.md`; read code closely for edge cases and logic bugs; run the targeted test file(s), `ruff check` on changed files, `ruff format --check`, and strict mypy. Run extra Python probes if useful to try to break it; any confirmed bug must be fixed and covered by tests.
2. Security/safety: secrets/API keys never logged or returned; auth headers correct; URL/redirect safety; untrusted input validation; error classification conservative (ProviderRefused only when certainly unbilled); no unsafe defaults or data leakage; workspace isolation/roles where applicable.
3. Test quality: tests assert meaningful behaviour, cover failure and security cases, use stand-ins only (no live keys), and are not trivial/skipped.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally in the worktree, add or adjust tests that prove the fix, and rerun targeted tests, ruff, and mypy. Preserve the builder's intended work; do not rewrite unrelated code. Do not run container tests. Return verdict PASS or FAIL with exact file/line evidence, exact commands/results, every bug found, and every fix made (with files changed and post-fix test evidence).

Worktree: /workspaces/agent-receipts-connections

Builder task and constraints:
You are one coding engineer on Heimdall, working in your own git worktree in the GitHub Codespace. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only your targeted tests and checks.

Repo layout: Python/FastAPI backend in `apps/api`. From `apps/api`, use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests. Run targeted tests with `.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider tests/<your file>.py`. Run `.venv/bin/ruff format <files>`, `.venv/bin/ruff check <files>`, and `.venv/bin/mypy <files>` (strict config). Keep edits focused on files listed in your task; if you must edit another file, make the smallest change and report it. Preserve unrelated work. Check official provider documentation with web search/fetch where available; do not guess provider behavior, and record assumptions.

In your final report state: files changed, exact test/ruff/mypy result lines, design choices, and gaps/blockers.

Task: receipts and usage show the connection used and why (including plan-exhausted paid fallback). Write ONLY:
- `apps/api/migrations/0018_attempt_connection.sql`
- `apps/api/tests/test_receipt_connections.py`
You may edit:
- `apps/api/src/heimdall_api/receipts.py`
- `apps/api/src/heimdall_api/usage.py`
- `apps/api/src/heimdall_api/ledger.py`
- `apps/api/src/heimdall_api/calls.py`
- `apps/api/src/heimdall_api/plan.py`
Keep changes additive/backward compatible where possible and report them.

Read first: `docs/connection-routing.md`, `receipts.py`, `usage.py`, `ledger.py`, `calls.py`, `plan.py`, `generate.py`, `migrations/0001_ledger.sql`, `migrations/0002_streaming.sql`, existing tests for receipts/usage (search `show_receipt`, `by=`, `usage`).

Implement:
1. Add nullable connection attribution columns to `core.attempts` via migration 0018: connection id (uuid, no FK that blocks deleting a connection later? store text/uuid snapshot instead; think about deletion: historical receipts must survive; prefer snapshot fields: `connection_id uuid`, `connection_provider text`, `connection_reason text`, `connection_paid_by text`, `connection_fallback boolean NOT NULL DEFAULT false`). Existing rows remain valid/null.
2. Extend `Plan`/`Call` minimally with optional connection attribution fields (defaults so existing tests still pass) and have `Calls` record them when reserving/creating attempts (settle/replace already carry attempts; ensure fallback attempt preserves attribution and marks fallback when switching from plan to paid/by-use). If `Calls` cannot create attribution without the future routing integration, expose a clean API and test it via optional Plan fields; do not fabricate connection info.
3. Receipts (`show_receipt` attempts): expose `connection` object/fields with id, provider, reason, paid_by, fallback; plus plain explanation strings (e.g. why selected: sticky/plan/cheapest/named; when paid because a plan ran out, `fallback: true` and clear message that a plan ran out). Legacy null stays null.
4. Usage: extend `read_usage` with grouping by connection (`by` literal `"connection"` for person route and key history) and include connection attribution in usage rows; show plan-to-paid fallback counts/cost if reasonable without breaking existing response keys. Keep existing `by=model/key/person/task` working and tests existing pass.
5. Tests: migration/ledger round-trip legacy + attributed attempts, receipt fields/wording, usage grouping/filter connection, fallback flag when plan exhausted -> paid (use direct ledger inserts or Calls with stand-in provider if practical), and no key leakage. Run targeted tests, ruff, mypy.


Focus: migration additive/backward compatible; legacy null attempts work; connection deletion must not destroy receipt history; fallback flag/message when plan runs out; usage grouping existing keys preserved; no key leakage; ledger/Calls changes do not break tests or billing invariants.
