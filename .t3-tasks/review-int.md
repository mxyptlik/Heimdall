You are the **integration reviewer** for Heimdall Task 3 on branch `task/t3-integration` in read-only worktree `/workspaces/agent-t3-review-int`.

The branch merges four Task 3 workstreams on top of `origin/feat/connection-routing` (`f77775a`): 1a offer-backed hold/failover repricing, 1b plan-limit backoff + try-now, 1c sticky named-model connections + selective rollback, 1d canonical identity + routing/key controls. The merge itself required conflict resolution in `calls.py`, `generate.py`, `plan.py`, `connection_service.py`, `choosing.py`, `connection_routes.py`, `preferences.py`, and `test_migrations.py`. Read `AGENTS.md`, `brain.md`, `docs/architecture-v2.md`, and `docs/connection-routing.md` first, then inspect `git log --oneline origin/feat/connection-routing..HEAD`, the individual branch diffs, and the merge diff.

Rules: do not modify repository files, do not commit or push, do not merge, do not touch other worktrees. You may create/drop temporary PostgreSQL databases and write temporary Python scripts outside the repo for reproduction. Never read `.env` or print secrets. Do not run container-marked tests.

Your job: verify the **integrated result** works across workstreams and does not regress existing behavior. Specifically:
- Audit the merge resolutions for semantic mistakes: `calls.py` `_fail_over_connection` combines 1a's replan loop (recomputes offer-backed payload/pricing/hold and skips unusable/over-cap offers) with 1c's sticky `ConnectionMemory` ledger replace/undo; `connection_service.py` resolve/with_offers/catalog_for combine 1a `usable` offers, 1b plan-state refresh + backoff, 1d connection policy/facts; `generate.py` combines 1a `serving_fields`, 1c sticky keys/memory/work_of gating/named-model behavior, 1d alias/policy snapshot/`connection_policy`; `plan.py` has both `replan` and `connection_memory`; `preferences.py` merges 1c `connection_for` with 1d policy fields; `test_migrations.py` keeps 0022/0023/0025 tests.
- Run the full non-container backend suite and targeted suites; compare counts with branch results (1a 1260, 1b 1263, 1c 1267, 1d 1285; expect ≥ ~1290 on merged). Run ruff format --check, ruff check, mypy.
- Verify migrations `0022`–`0025` apply together freshly, and upgrade paths: 0022 upgrade from pre-0022; 0023 upgrade from 0021/0022 with populated connections/sessions; 0025 added to plan usage. Check db.py migration ordering and tests.
- Verify legacy zero-stored-connections path (OpenRouter/scorecard) is unchanged, including auto/named behavior and failover/rollback early returns.
- Check cross-workstream behavior: sticky connection memory with named model + policy/key allowed; prefer tier vs sticky ordering; failover on refused connection updates plan/offer/hold and memory attempt set; plan backoff refresh on failover; explicit header policy refusal; key narrowing + pinned/only models; receipts/decision JSON includes offer evidence + policy snapshot without secrets; try-now/usage route interactions; leaving cleanup for session_connections.
- Check docs (`docs/connection-routing.md` and other touched docs) match merged behavior; check TypeScript/web types or any other code that consumes changed response shapes; check test fixtures/migration test constants updated for all four migrations.
- Look for dead code, duplicated logic, unreachable branches, unused helpers, and conflicts where one branch's feature silently overrides another's (e.g. saved model vs named model, auto_switch vs policy, sticky vs plan backoff, offer facts vs scorecard, key options vs policy options).

Run from `apps/api`:
`.venv/bin/ruff format --check src tests && .venv/bin/ruff check src tests && .venv/bin/mypy`
`.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider -m "not container" tests`
(and targeted suites while full runs if helpful).

Finish with a prioritized report: **Critical / High / Medium / Low**, each finding with file:line, evidence/repro, why it matters, suggested fix. Include a short verdict on whether the merged branch is safe to merge back into `feat/connection-routing` after fixes. Do not fix code yourself.
