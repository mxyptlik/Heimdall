You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs, security defects, omissions, and edge-case failures you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values.

Read the builder task included below, then inspect `git status --short`, `git diff`, and new untracked files. Verify:
1. Functionality and omissions against the builder task, `docs/connection-routing.md`, and existing APIs/tests; run targeted tests, ruff format/check, strict mypy, and extra probes to try to break it.
2. Security/safety: secrets never in logs/repr/decisions/receipts; auth/URL/redirect safety; validation; conservative error handling; workspace isolation/roles; spending cap/hold invariants.
3. Test quality: meaningful assertions, failure/security cases, no live keys, no skips.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally, add/adjust regression tests, and rerun targeted tests, ruff, mypy. Preserve intended work; do not rewrite unrelated files. Do not run container tests. Do not fix unrelated known failures from other worktrees unless your task owns that file. Report verdict PASS or FAIL with exact commands/results, bugs found, fixes made, files changed, and remaining gaps.

Worktree: /workspaces/agent-offer-matching

Builder task:
You are one coding engineer on Heimdall in the GitHub Codespace. Work only in your given worktree. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only targeted tests/checks. Use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy` from `apps/api`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests.

Base branch `feat/connection-routing` at commit `e679b24` already contains all builder and verifier work: provider adapters (`adapter_*.py`), registry placeholder (`adapters.py`), `costs.py`, `choosing.py`, `offer_matching.py`, `plan_usage.py`, migrations 0016-0018, connection stores/routes, receipts/usage attribution. Read the relevant files and existing tests before changing anything. Preserve unrelated work; make focused changes; add regression tests for every behavior and fix. Do not revert existing changes. Other integration agents work in parallel in other worktrees, so do not assume their changes exist yet; implement clean interfaces and document assumptions.

Run `.venv/bin/ruff format` on changed files, `.venv/bin/ruff check` on changed files, `.venv/bin/mypy` on changed source/test files, and targeted pytest. Final report: files changed, exact commands/results (tests, ruff, mypy), wiring/API added, gaps/blockers.

Task: offer matching / offer-backed model catalog integration.

Primary files: new `apps/api/src/heimdall_api/offer_catalog.py`, new `tests/test_offer_catalog.py`, and minimal edits to `catalog.py`/`live.py` if needed. Do not edit `generate.py`/`calls.py`/`plan.py` (connection-routing task owns request-path wiring).

Read `offer_matching.py`, `offer_card.py`, `offer.py`, `offer_store.py`, `catalog.py`, `live.py`, `lineup.py`, `ranking.py`.

Requirements:
1. Build a pure, documented adapter from stored `Offer`s + scorecard cards to the model-choice shape the router needs:
   - use `offer_matching.group_offers` strictly (no fuzzy/wrong-card matching; unmatched offers remain separate, never merged into another card);
   - per matched model card, expose the offers on each connection/provider with their individual facts: limits, doors/formats, prices, privacy, paid_by/allowances;
   - expose helper to select the facts for a request/connection and compute a price/cost for a model through a specific offer or best eligible connection (reuse `choosing.py`/`costs.py` where appropriate; no floats for money; unknown facts remain None, never guessed).
2. Integrate with `LiveRouter`/catalog only as much as needed so a model's eligibility/cost can be evaluated from offers matched to cards when offers are supplied for a workspace, while preserving the existing scorecard-only behavior when no offers are given (existing tests must keep passing). If full `LiveRouter` rewrite is risky, add an explicit offer-backed view/hook and document how request path calls it; do not silently mix unmatched offers.
3. Tests: exact card matches group multiple offers; unmatched lookalike/variant offers never attach to a card; per-offer facts (price/window/door/privacy) preserved; best eligible offer/cost chooses correctly; unknown price stays unknown; no-connections/no-offers fallback unchanged; deterministic ordering. Use synthetic offers/cards and shipped fixtures only.
4. Targeted tests, ruff, mypy. Report public API for the connection-routing integration.


Focus: strict card matching, no wrong/fuzzy merge, unmatched preserved; offer_catalog per-offer facts/limits/prices/doors accurate; LiveRouter.with_offers preserves existing behavior when no offers; unknown limits/prices conservative; tests/ruff/mypy.
