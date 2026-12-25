# Review fixes for task/t3-integration

Written 2026-12-25 after a review of the four task 3 branches. The 1a and 1b problems were reproduced by running task/t3-integration at 09feee2. The 1c and 1d problems were confirmed in its code.
One agent at a time should edit these files, because the fixes overlap in calls.py, generate.py, connection_service.py and preferences.py. Suggested order: 1b, 1a, 1c, 1d.
Check each item against the current code first; skip what is already fixed and say so.

Two tests failed in the full run at 09feee2 (1332 passed): test_reader.py::test_a_single_slot_is_free_again_when_the_reading_returns (302500 nanos still held, expected 0) and test_refresh.py::test_two_refreshers_at_once_make_one_request (2 requests, expected 1). Both may be timing problems, but the first is about held money: find and prove the cause, do not just rerun or loosen them.

The owner has not decided two things, so leave them as they are: selecting a whole maker or family, and the fixed list of short model names.

## 1b

Review fix for workstream 1b (plan usage), in apps/api/src/heimdall_api/{plan_usage,plan_routes,config,app}.py. The owner approved fix 1 on 2026-12-25: it changes the earlier rule only for rate limits. The 15 minute to 8 hour schedule stays for used-up plans.

1. Short waits for "slow down". A 429 of kind `rate_limit` with no Retry-After and no explicit reset currently blocks the whole connection for 15 minutes, doubling to 8 hours. Required: rate limits get their own short schedule, default start 30 seconds, factor 2, cap 15 minutes, configurable in config.py in the same style and documented in apps/api/README.md. Retry-After and explicit resets are still honoured. Used-up plans, quota, credits, spend limits and entitlement keep 15 minutes to 8 hours.
2. A burst counts once. Six refusals within one second currently raise attempts to 6, which means an 8 hour block. Required: a refusal raises `attempts` and extends the wait only if the previous wait was already over when it arrived (a real failed retry) or if its kind is more serious than the stored one (rate limit -> used up). Otherwise it leaves attempts and next_check_at alone, but an explicit reset or a longer Retry-After is still taken. Changing from one schedule to the other starts at that schedule's first wait. This must hold for truly simultaneous calls on several workers, so decide it atomically in the database (row lock or one statement), not by read-then-write. try-now must still work and a failed try must still grow the wait.
3. A bad request must not block a connection. Today a 400 whose text merely mentions "rate limit", "credits" or "quota" marks the whole connection as limited for every provider, and so does such a 403 for OpenAI, Anthropic, Google and Vercel. Required: for 400, 403, 404, 413 and 422 decide from structured error codes or types, never from words found anywhere in the message. Documented exception: Anthropic can return 400 `invalid_request_error` for an exhausted credit balance or a reached usage limit; recognise only messages that START with those documented sentences, checked against Anthropic's official docs, and leave one out if you cannot confirm it. Keep OpenRouter's structured budget metadata and OpenCode's entitlement error.
4. Delete the unreachable second half of `classify_opencode` after its first return.
   Tests: both schedules exactly; 20 simultaneous refusals against the real test database give one attempt and the first wait; a failed retry after the wait grows it; rate limit then used up moves to the long schedule; each provider with 400 `Invalid tool result: 'the API returned rate limit exceeded'` and 403 `model not enabled; check your quota page` is NOT limited; real 402 and 429 quota errors still are.

## 1a

Review fix for workstream 1a (offer-backed hold), in apps/api/src/heimdall_api/{choosing,connection_service,offer_catalog,plan}.py.

1. Long chats are wrongly refused when the caller gives no answer limit. `effective_output_tokens` reserves min(32000, offer output limit) and `_check_offer` then refuses with `too_long_for_context`, although `make_plan` would shrink the answer to the room left. Proven: offer context 200000 and output 64000, 180000 input tokens, no limit from the caller -> 503 (it was served before this branch). Context 131072, output 32768, input 110000 -> 503.
   Required: when `output_default` is true, the default must also shrink to the room left in the offer's context, using the same rule as `make_plan` (its 1.1 input margin and EXPECTED_OUTPUT_TOKENS floor). Put that rule in ONE shared helper used by both places. A default answer length must never by itself make an offer ineligible while the input fits the context. An input that does not fit is still refused. A limit the caller gave explicitly keeps being checked strictly, as now.
   The money held must still cover the answer limit actually sent, and same-model failover must recompute it for the next offer.
   Tests: the two cases above through `ConnectionService.resolve` AND through the auto model choice (`LiveRouter.with_offers`); an input larger than the context is refused; an explicit limit that does not fit is refused; the hold matches the limit sent; failover to an offer with a smaller context.

## 1c

Review fix for workstream 1c (sticky connections), in apps/api/migrations/0023_session_connections.sql and apps/api/src/heimdall_api/{ledger,preferences,generate,calls,plan}.py. Migration 0023 is unreleased, so edit it in place.

1. A second request in the same conversation, sent while the first is still running, loses the conversation's connection: the pending write overwrites the saved value and `connection_for` then returns `before=None`. Agents often send requests in parallel, and a switch loses the provider's cache. Required: keep the committed connection separately from a pending one (for example a `committed_connection_id` column, also ON DELETE SET NULL and backfilled). A pending write never hides the committed value. A sibling request prefers the committed connection; if none was ever committed it may use the pending one as a hint for CHOOSING only. A pending value is still never a rollback target. A row left pending by a crashed process must not lose the committed connection. All existing rollback and compare-and-set rules stay.
2. `connection_for` costs one extra database trip on every request (measured 10.1 against 9.1 without this branch, tests/speed.py). Required: read the connection memory inside the existing `PreferenceStore.with_balance` statement, for auto and named requests, and remove the separate query. A request must make no more trips than the base commit f77775a; prove it with a test that counts trips and report both numbers from `SPEED_REQUESTS=80 .venv/bin/python -m pytest -q -s -p no:cacheprovider tests/speed.py`.
3. The memory is carried twice: on the plan and in the `Ledger._memories` dictionary, which keeps entries for ever when a release returns early or raises. Keep one explicit mechanism, passed as an argument, and delete the dictionary.
   Tests: committed A, request 1 running on B, request 2 prefers A; no committed value, sibling gets the pending hint; request 1 fails and A is kept; crash leaves a pending row and A is still preferred; deleting a connection clears both columns; auto and named share it.

## 1d

Review fix for workstream 1d (routing controls), in apps/api/src/heimdall_api/{policy,generate,calls,connection_service,receipts}.py. Do NOT change the maker/family selection: the owner is still deciding about it.

1. Receipts name the wrong connection after a switch. When a call moves to another connection or a backup model, `decision["policy"]`, its copied top-level fields and `policy_why` still describe the first one ("Served through provider opencode-go" when opencode-zen answered). test_policy_serving.py currently asserts this wrong result; correct that test. Required: the rules part (modes, targets, lists, key narrowing) stays frozen as it was when the decision was made, but the serving part (resolved model, connection provider, matched target, effect and rank, and the sentence) describes the connection and model that finally served. If a switch happened, say in one plain sentence what was tried first. Cover same-model failover and a backup model.
2. The policy snapshot is stored twice in each decision, once under "policy" and once spread at the top level. Keep it only under "policy", with requested_model, resolved_model and alias_used also at the top level if existing readers need them. Check apps/web for readers before removing anything.
   Tests: receipts for failover and for a backup model; the policy appears once in a decision.

## Rules

- Work only in this worktree and on its current branch. The base is task/t3-integration at 09feee2 or later. Do NOT merge, rebase, or touch other worktrees or branches.
- Read AGENTS.md and docs/connection-routing.md first, then the files named above.
- For each numbered fix, write the test first, see it FAIL on the current code, then fix the code. Say in your summary which tests failed before.
- Smallest clear change. No new dependencies, no unrelated refactoring, no long comments. Delete code you make unnecessary.
- Never read .env files, never print environment variables or keys. The repository is public.
- Before finishing, from apps/api: `.venv/bin/ruff format --check src tests && .venv/bin/ruff check src tests && .venv/bin/mypy`, the targeted tests, then the full suite: `.venv/bin/python -m pytest -q --tb=short -p no:cacheprovider -m 'not container' tests`. Do not run container tests.
- Update docs/connection-routing.md where behaviour changed, stating only what you verified.
- Commit with a clear message and push to origin on this same branch. End with a short summary: changes, tests and results, remaining risks. Report failures honestly.
