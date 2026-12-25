You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs, security defects, omissions, and edge-case failures you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values.

Read the builder task included below, then inspect `git status --short`, `git diff`, and new untracked files. Verify:
1. Functionality and omissions against the builder task, `docs/connection-routing.md`, and existing APIs/tests; run targeted tests, ruff format/check, strict mypy, and extra probes to try to break it.
2. Security/safety: secrets never in logs/repr/decisions/receipts; auth/URL/redirect safety; validation; conservative error handling; workspace isolation/roles; spending cap/hold invariants.
3. Test quality: meaningful assertions, failure/security cases, no live keys, no skips.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally, add/adjust regression tests, and rerun targeted tests, ruff, mypy. Preserve intended work; do not rewrite unrelated files. Do not run container tests. Do not fix unrelated known failures from other worktrees unless your task owns that file. Report verdict PASS or FAIL with exact commands/results, bugs found, fixes made, files changed, and remaining gaps.

Worktree: /workspaces/agent-receipts-wiring

Builder task:
You are one coding engineer on Heimdall in the GitHub Codespace. Work only in your given worktree. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only targeted tests/checks. Use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy` from `apps/api`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests.

Base branch `feat/connection-routing` at commit `e679b24` already contains all builder and verifier work: provider adapters (`adapter_*.py`), registry placeholder (`adapters.py`), `costs.py`, `choosing.py`, `offer_matching.py`, `plan_usage.py`, migrations 0016-0018, connection stores/routes, receipts/usage attribution. Read the relevant files and existing tests before changing anything. Preserve unrelated work; make focused changes; add regression tests for every behavior and fix. Do not revert existing changes. Other integration agents work in parallel in other worktrees, so do not assume their changes exist yet; implement clean interfaces and document assumptions.

Run `.venv/bin/ruff format` on changed files, `.venv/bin/ruff check` on changed files, `.venv/bin/mypy` on changed source/test files, and targeted pytest. Final report: files changed, exact commands/results (tests, ruff, mypy), wiring/API added, gaps/blockers.

Task: receipts and usage connection wiring audit/completion.

Primary files: `receipts.py`, `usage.py`, `ledger.py`, new `tests/test_receipt_usage_wiring.py`; only change `calls.py`/`generate.py`/`plan.py` if a real gap requires it and report. Read the existing attribution changes in `e679b24` (`calls.py`, `generate.py`, `ledger.py`, `receipts.py`, `usage.py`, `migrations/0018_attempt_connection.sql`, `test_receipt_connections.py`), plus `choosing.py` reason names and `docs/connection-routing.md`.

Requirements:
1. Ensure a request that was routed through a connection records and returns: connection id/provider, selection reason, paid_by, fallback flag, and a safe plain-English why. Make reason mapping cover `choosing.py` choice reasons (`named_connection`, `same_conversation`, `plan_renews_soonest`, `cheapest_paid_by_use`, etc.) and preserve unknown strings safely. Plan-to-paid fallback must be clear on receipts and usage. Legacy attempts with null attribution must remain valid/null, and deleting a connection must never blank historical receipts (snapshot fields).
2. Audit `usage.py` changes for correctness/compatibility: existing response keys for `by=model/key/person/task` unchanged; `by=connection` groups by snapshot connection id/provider, includes fallback counts/explanations; `key_usage_route` supports connection safely; no key leakage; invalid filter values rejected. Ensure amounts still sum to cap semantics (released attempts excluded; unknown counts held).
3. Ensure streaming/non-streaming receipts and all three formats expose attribution consistently. If connection attribution fields on Plan are populated by the connection-routing agent after merge, add the minimal end-to-end test using a fake/adapter or direct Plan/Calls stand-in proving attribution flows into ledger and receipt/usage; otherwise test via ledger rows and document the wiring point. Do not duplicate Plan fields or break existing tests.
4. Fix any bugs you find in existing attribution code (e.g., cost calculation in show_receipt currently reads attempts as dicts? verify), add regression tests. Run relevant existing tests (`test_receipt_connections.py`, `test_usage_and_leaving.py`, `test_receipts.py` if present) and new tests; ruff/mypy clean.


Focus: attribution flows into ledger/receipt/usage, reason mapping, plan-to-paid fallback messaging, legacy null rows, connection deletion preserves history, usage grouping existing keys unchanged and sums match cap, key safety, leaving change does not conflict semantically, tests.
