You are an independent verifier/checker and fixer on Heimdall in the GitHub Codespace. You MAY and SHOULD fix real bugs, security defects, omissions, and edge-case failures you confirm, but only inside the builder worktree given below. Do not commit or push, and do not read `.env` or print secret values.

Read the builder task included below, then inspect `git status --short`, `git diff`, and new untracked files. Verify:
1. Functionality and omissions against the builder task, `docs/connection-routing.md`, and existing APIs/tests; run targeted tests, ruff format/check, strict mypy, and extra probes to try to break it.
2. Security/safety: secrets never in logs/repr/decisions/receipts; auth/URL/redirect safety; validation; conservative error handling; workspace isolation/roles; spending cap/hold invariants.
3. Test quality: meaningful assertions, failure/security cases, no live keys, no skips.

If you find a confirmed bug, edge-case failure, or security defect: fix it minimally, add/adjust regression tests, and rerun targeted tests, ruff, mypy. Preserve intended work; do not rewrite unrelated files. Do not run container tests. Do not fix unrelated known failures from other worktrees unless your task owns that file. Report verdict PASS or FAIL with exact commands/results, bugs found, fixes made, files changed, and remaining gaps.

Worktree: /workspaces/agent-connection-routing

Builder task:
You are one coding engineer on Heimdall in the GitHub Codespace. Work only in your given worktree. Do not commit or push. Do not read `.env` or print secret values. Do not run the full test suite; run only targeted tests/checks. Use `.venv/bin/python`, `.venv/bin/ruff`, `.venv/bin/mypy` from `apps/api`. PostgreSQL is running and `TEST_DATABASE_URL` is set for DB tests.

Base branch `feat/connection-routing` at commit `e679b24` already contains all builder and verifier work: provider adapters (`adapter_*.py`), registry placeholder (`adapters.py`), `costs.py`, `choosing.py`, `offer_matching.py`, `plan_usage.py`, migrations 0016-0018, connection stores/routes, receipts/usage attribution. Read the relevant files and existing tests before changing anything. Preserve unrelated work; make focused changes; add regression tests for every behavior and fix. Do not revert existing changes. Other integration agents work in parallel in other worktrees, so do not assume their changes exist yet; implement clean interfaces and document assumptions.

Run `.venv/bin/ruff format` on changed files, `.venv/bin/ruff check` on changed files, `.venv/bin/mypy` on changed source/test files, and targeted pytest. Final report: files changed, exact commands/results (tests, ruff, mypy), wiring/API added, gaps/blockers.

Task: connection routing integration into the request path.

Primary files: new `apps/api/src/heimdall_api/connection_service.py`, new `tests/test_connection_serving.py`, migration `apps/api/migrations/0019_session_connection.sql` if needed for sticky connection. You may edit `generate.py`, `plan.py`, `calls.py`, `app.py`, `preferences.py`, `ledger.py`, `adapters.py` minimally to wire this. Read `docs/connection-routing.md`, `choosing.py`, `offer_matching.py`, `plan_usage.py`, `connections.py`, `offer_store.py`, `catalog.py`, `live.py`, `generate.py`, `plan.py`, `calls.py`, `preferences.py`, `ledger.py`, `app.py`, existing tests.

Requirements:
1. Backward compatibility: workspaces with **zero** stored connections keep the existing single env-provider/OpenRouter path exactly (all existing tests must keep passing conceptually; run targeted existing tests that you might affect).
2. When a workspace has enabled connections, resolve them via `ConnectionStore` and use `choosing.choose_connection` / `RequestFacts` for the chosen model:
   - Load stored offers for each connection's provider (`OfferStore.present(provider_id)`), match/group only by proven identity using `offer_matching` (`group_offers`/`match_card`); never use offers from another workspace/provider as if they belonged to a connection. If a workspace connection has no offer for the chosen model, rule it out via chooser, do not silently send anyway.
   - Load plan snapshots from `PlanUsageStore.for_workspace`, convert availability at request time into `choosing.PlanState` (used-up/limited excluded; renewal times preserved; unknown handled by chooser).
   - Build `RequestFacts`: format name matching `connections.Provider.formats` (`chat_completions` for Chat, `messages` for Anthropic format, `responses` for Responses), media needs/tools/structured-output/window from request/offers, `no_training`, named connection from optional `Heimdall-Connection` UUID header (400 on malformed), conversation sticky connection from saved session.
   - Use provider base URL from `connections.BY_ID[provider].base_url` (not bare offer door roots; Anthropic needs `/v1`). Decrypt only the selected connection key via `ConnectionStore.secret_for`; never put the key in decision JSON, logs, receipts, or exception strings. Put the ephemeral `Route` on `Plan` with `repr=False`; populate existing Plan attribution fields (`connection_id`, `connection_provider`, `connection_reason`, `connection_paid_by`, `connection_fallback`) from the choice.
   - If no connection can serve the chosen model: raise a clear `ApiError` (e.g. 400/503 `NO_SUITABLE_CONNECTION` with safe details) rather than silently using another provider/account. Support `auto_switch=False` and named connection via chooser semantics.
3. Dispatch: Calls must use the Plan's Route adapter (`adapters.adapter_for`) when present, fall back to the legacy provider when absent. Update app wiring so Calls can construct route adapters (client + provider_idle_s) without breaking existing tests. Keep `open`/stream semantics.
4. Failover: on a `ProviderRefused` (certainly unbilled) before any answer bytes, try the next eligible connection for the same model using `choosing.failover_decision` before falling back to a backup model; never switch model through connection failover, never after bytes/uncertain billing. Store/attribution must reflect the connection actually used; mark fallback when plan -> paid.
5. Sticky conversation: persist the chosen connection with the session (migration 0019 if needed; extend existing `sessions` query/model/ledger save/rollback with default-compatible fields) so an ongoing conversation prefers it; new conversations after plan renewal prefer plan. Keep existing session tests passing.
6. Tests: unit/integration with fakes for chooser wiring, route dispatch, no-connections legacy path, no-eligible connection, key never in repr/decision, sticky preference, plan -> paid auto_switch, named/off behavior, pre-byte unbilled same-model failover and no failover after bytes/uncertain, DB session persistence if you add migration. Add regression tests for every fix. Run targeted tests, ruff, mypy.

Note: other tasks add registry/offer/cost/plan/receipt wiring in parallel; document any interface you assume so merge is clean.


Focus: no-connections legacy path unchanged; workspace connections + stored offers + plan snapshots choose correctly; no cross-workspace/account fallback; route uses provider base URL and decrypts only selected key; key never in repr/decision/log; Plan attribution correct; pre-byte certain-unbilled same-model failover only; sticky session migration/default compatibility; named/off auto_switch; tests meaningful. Note: 2 leaving test failures in this worktree are caused by separate database-leaving-fix not merged; do not edit leaving.py, but ensure your own tests pass.
