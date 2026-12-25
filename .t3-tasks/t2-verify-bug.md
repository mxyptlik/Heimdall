You are **T2-BugSearch**, adversarial read-only verifier for Task 2 / P1-1 provider-offer fact enrichment on branch `task/provider-fact-enrichment` at commit `afc93bb` in worktree `/workspaces/agent-t2-verify-bug`. Do NOT modify repo files, branches or worktrees; temp scripts only inside `.verify-tmp/`; never /tmp, /home, other `/workspaces/agent-*` worktrees or external paths; never .env; no container tests; no real provider keys required.

Context/owner-approved design:
1. Prices only from model-prices.com; models.dev never sets a price; models.dev cross-check: absent price or >4x apart => price not used; models.dev fills limits/abilities only (missing fields); no trusted price => model not used; last good prices last at most 7 days then stop and alert admin (error log only).
2. Matching fixed provider map + exact model id; no name/family/case fallback; raw provider rows stay raw, fill gaps at read time; existing offer tables, no migration.
3. Anthropic strict rule (`claude-opus-5-6` -> `anthropic/claude-opus-5.6`, exactly one card must match; offer.id unchanged; dated ids unmatched).
4. Tests: provider list->store->chooser, outages, bad/changed prices, etc.
5. Scope only allowed files + new test file; OpenAI priced direct models Responses-only; 1h cache bug outside scope.
Claude says Bug search and Integration passed; Security/Functionality/full test still running; one test failed so far (not identified), branch NOT READY TO MERGE.

Your job: hunt bugs/edge cases/regressions in the actual branch code:
- Price trust/staleness/time: 7-day boundary exact semantics (<=7 days? age based on fetched_at/observed? clock injection; stale cache fallback; partial/missing timestamps; out-of-order updates; model-prices outage vs stale last-good; admin alert once/per refresh; stale price never silently used).
- Disagreement rule: >4x comparison exact ratio boundaries (4.0 vs >4), zero/negative/missing/None prices, per-token vs per-million normalization, currency/precision/Decimal rounding, cache_read/cache_write/context tiers, per-request prices; ensure provider price always wins when present; models.dev price never copied even when model-prices absent; price=None fail closed.
- Matching: provider map uniqueness/normalization exact, unknown provider rejected; exact model id vs aliases/dates/case; Anthropic rule ambiguous multiple cards (must reject), card identity, offer.id unmodified; no fill from wrong provider/entry; raw row immutability; read-time fill does not leak stale filled facts after provider changes/removals; existing offer_store behavior/connection isolation/legacy zero-connection.
- Fallback/outage: model-prices fetch failure preserves last good <=7d then expires; models.dev failure does not remove provider facts; concurrency/refresh races; logs contain no secrets/raw bodies.
- Tests: look for wrong assertions, untested paths, nondeterminism (timing/date/current day), search for any obviously failing test from Claude's run; run targeted suites + temp repros; don't run full suite (Integration verifier does).

Output prioritized findings Critical/High/Medium/Low with file:line, exact repro/evidence, why it matters, suggested fix; list verified areas and residual risks. Do not edit.