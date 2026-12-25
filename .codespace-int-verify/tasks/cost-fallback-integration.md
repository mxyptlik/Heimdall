You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs, security defects, omissions, and edge-case failures you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values.

Read the builder task included below, then inspect `git status --short`, `git diff`, and new untracked files. Verify:
1. Functionality and omissions against the builder task, `docs/connection-routing.md`, and existing APIs/tests; run targeted tests, ruff format/check, strict mypy, and extra probes to try to break it.
2. Security/safety: secrets never in logs/repr/decisions/receipts; auth/URL/redirect safety; validation; conservative error handling; workspace isolation/roles; spending cap/hold invariants.
3. Test quality: meaningful assertions, failure/security cases, no live keys, no skips.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally, add/adjust regression tests, and rerun targeted tests, ruff, mypy. Preserve intended work; do not rewrite unrelated files. Do not run container tests. Do not fix unrelated known failures from other worktrees unless your task owns that file. Report verdict PASS or FAIL with exact commands/results, bugs found, fixes made, files changed, and remaining gaps.

Worktree: /workspaces/agent-cost-fallback

Builder task:
You are one coding engineer on Heimdall in the GitHub Codespace. Work only in your given worktree. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only targeted tests/checks. Use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy` from `apps/api`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests.

Base branch `feat/connection-routing` at commit `e679b24` already contains all builder and verifier work: provider adapters (`adapter_*.py`), registry placeholder (`adapters.py`), `costs.py`, `choosing.py`, `offer_matching.py`, `plan_usage.py`, migrations 0016-0018, connection stores/routes, receipts/usage attribution. Read the relevant files and existing tests before changing anything. Preserve unrelated work; make focused changes; add regression tests for every behavior and fix. Do not revert existing changes. Other integration agents work in parallel in other worktrees, so do not assume their changes exist yet; implement clean interfaces and document assumptions.

Run `.venv/bin/ruff format` on changed files, `.venv/bin/ruff check` on changed files, `.venv/bin/mypy` on changed source/test files, and targeted pytest. Final report: files changed, exact commands/results (tests, ruff, mypy), wiring/API added, gaps/blockers.

Task: cost fallback integration for providers without dollar costs.

Primary files: `apps/api/src/heimdall_api/costs.py`, `calls.py`, `plan.py`, `ledger.py`, new migration `apps/api/migrations/0020_calculated_cost.sql` if needed, new `tests/test_cost_fallback.py`.

Read `costs.py`, `formats/*`, `calls.py`, `plan.py`, `generate.py`, `ledger.py`, migrations `0002_streaming.sql`/`0013_one_trip.sql`, `test_costs.py`, `test_receipt_connections.py`.

Requirements:
1. For providers that do not report a dollar cost (OpenAI, Anthropic, Google, Vercel, and any response without `usage.cost`), compute exact cost from token usage and the chosen model's prices using `costs.cost_of` with `pool.Model` (and `Offer` pricing when a Plan carries offer pricing). Keep provider-reported costs (including plan `cost: 0` for OpenCode Go/plan connections) as authoritative. No guessing when tokens/prices are missing: settle unknown as before.
2. Extend `Plan` minimally with optional pricing/model reference (default None, `repr=False` as needed) and populate from `make_plan` where model/offer available. Do not put API keys/secrets in Plan or decision JSON.
3. Wire cost calculation into `Calls._finish`: if `fmt.usage(outcome)` yields None, try `costs.cost_of` from token usage + Plan pricing; only settle as cost-known when tokens and prices are complete. Preserve hold/cap invariants: never settle above hold silently; log the existing over-hold error and retain ledger cap behavior; never change `state`/billing semantics.
4. Persist a truthful `cost_source` for calculated costs: migration `0020_calculated_cost.sql` may extend the attempt cost-source constraint and redefine/adjust settlement (see `core.settle` in migration 0013) so calculated token costs are distinguishable from provider response/lookup costs; keep existing ledger SQL signatures compatible or update all callers/tests. Receipts must show that source safely. If redefining SQL is too risky, use a compatible additive approach and explain; do not falsely label calculated costs as provider response/lookup.
5. Tests: exact settled cost for Chat/Responses/Messages under stand-in outcomes with no usage.cost; provider-reported cost preserved (including zero plan cost); missing token/prices -> settle unknown; cache tokens and long-context tier; cost_source/cost in receipt; hold/cap behavior; existing targeted tests (`test_costs.py`, relevant calls/ledger/receipt tests) pass. ruff/mypy clean.


Focus: exact token cost settlement for all formats, provider-reported cost preserved (including plan zero), missing tokens/prices => unknown, cost_source truthful and SQL/ledger signatures compatible, hold/cap invariants, no float/rounding errors, existing tests pass.
