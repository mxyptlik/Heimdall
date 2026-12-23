# Reader F: model-router, WilmerAI, llm-router, ClawRouter, ccproxy

Read only. Nothing run. "Inferred" marks my own reading.

## 1. open-world-project/model-router (MIT, Hermes plugin)

**Decides.** (1) A pinned session (`/model`, `/t1-t5`) is skipped. (2) Same message text as last time: keep the tier. (3) "T3" or "tier 3" in the message wins; 3+ different tiers named means "talking about tiers"; 2 means take the higher. (4) Short acknowledgement goes to tier 1. (5) A small LLM returns a digit 1-5, told to pick lower when unsure; it sees 800 chars plus two earlier answers.

**Again/stay.** Every new user message. Inside a tool loop, 2 consecutive tool errors bump one tier (cap 4); after an answer it drops back to the base tier. No other stickiness.

**Disqualifies.** Nothing.

**Unsure/failure.** Tier 2.

**Outcome learning.** Only the live error counter. Nothing stored.

**Results.** None.

**Useful.** Escalate mid-task on repeated tool failures: a cheap live signal. For us: count structured tool errors, move to the next model that passes all filters, log it, and keep it there while the task lasts.

**Avoid.** Error detection is a substring test, so `"error": null` counts as an error. De-escalating after each response may give the stronger model only one call (inferred). Keyword tier requests misfire on ordinary text.

## 2. SomeOddCodeGuy/WilmerAI (GPL-3, ideas only)

**Decides.** A configurable "categorisation workflow" of LLM steps (shipped example: one analyses the last messages against category descriptions and re-checks itself, the next returns one word). The word is substring-matched to a category (`prompt_categorization_service.py:149`). Each category is a hand-built workflow naming its endpoint. No match after N tries (default 1) runs the default workflow.

**Again/stay.** Every request. No stickiness.

**Disqualifies.** Nothing. Failover: any exception goes to `backupEndpointName` (chains, cycle check). A public-host backup is blocked unless `allowRemoteBackup`. Streams fail over only before the first token (`llm_api.py:91-145, 327-550`).

**Unsure.** Default workflow.

**Outcome learning.** None.

**Useful.** (a) The classifier prompt asks "has the topic ended or changed?" (a thank-you should not keep the coding model). Use this in our re-look step. (b) "No fail-over after first token". (c) A fail-over must not silently send data somewhere less trusted: make it a disqualifier.

**Avoid.** Substring category match can hit the wrong category. Two LLM calls before every answer. Failing over on any exception includes bad requests.

## 3. ypollak2/llm-router (MIT)

Live path: `router.py:4851 route_and_call` -> `_build_and_filter_chain` (446) -> `_dispatch_model_loop` (3176). The Claude Code proxy (`proxy/tiers.py`) and hooks are separate paths with different rules.

**Decides.** Classify task type and complexity. Start from a session-built table or a static profile chain, reordered by benchmark score x (1-failure pen) x (1-latency pen) x (1-rating pen); within 5% of the tier leader, cheaper first (`benchmarks.py:631`; skipped for BUDGET). Filter and inject (local, CLI agents, pins). Epsilon-greedy bandit (0.10) moves one model to the front by `quality x $0.05 - avg_cost`, latency breaks ties; needs 30 samples; quality is "non-empty, non-deferral" until 20 judged (`bandit.py`, `telemetry.py`). Then walk the chain.

**Again/stay.** `route_and_call` has no conversation stickiness. The proxy does (`tiers.py:1218-1400`): keep the last model unless the complexity class rose, the prompt cache is cold (1 h idle), or a correction/two failed tools escalates. It prices the switch as prefix tokens x cache-write rate. Their note: switching after call 1 cost $1.07 vs $0.78 for staying (n=3 switches).

**Disqualifies.** Provider not reachable; block/allow lists; resource map says not connected; missing vision/window (only when known); measured failure of a local model on a task x tier (n>=60; eligible only if gap to reference <=3 points and 95% lower bound >=-10, `eligibility.py`); breaker open (2 failures, 30 s; rate limit 15 s or Retry-After); over budget or per-call cap; heuristic quality average <0.4 after 3 calls.

**Missing/nothing fits.** Filters mostly fail open. An empty text chain gets a floor chain (local, CLI, static) but still honouring blocks; then `NoRoutableModelsError`. Every skip records a named cause.

**Learning whether it worked.**
- Judge: sampled 10%, queued, graded later by a different model (none available = ungraded, never 0). Correctness weighted 0.6. They report 0 of 1,608 decisions had ever been graded before the queue.
- Redo detection: correction phrases, re-ask prefixes, 5-gram Jaccard >=0.8 repeat; a paraphrase detector. Offline or shadow; the redo source is switched off (`REDO_SOURCE4_ENABLED=False`) pending blind validation.
- Class breaker (`quality_breaker.py`): per (entry point, task type), last 50 units, opens at >=50% redo+discarded with >=20 known; unknowns excluded both sides; 24 h, then a 5-unit probe. Research and test sessions excluded. **Wired to hooks and proxy only, not `route_and_call`.**
- Inline judge cascade: off by default. Strict "verified by test" metric reads blind (no verifier).
- Outcome linking is per session, so they call the counts upper bounds.

**Results.** RouterArena 72.35, 72.59% accuracy, self-graded, a separate kNN submission; no grader output in repo. Judge rubric: 58.8% -> 100% on 17-18 hand-labelled holdout items (tiny).

**Useful.** (1) Class breaker: stops a bad (task, model) pairing with no training. Key it by task x model, count verified signals. (2) Three states used/redo/unknown. (3) Judge queue out of band, independent family. (4) Stickiness with a priced switch and cold-cache exception. (5) Named skip causes. (6) Non-inferiority bar with a lower bound before trusting a cheap model; with little data, make it a preference, not a hard filter.

**Avoid.** The heuristic quality skip has no expiry: once skipped a model gets no new scores (`quality_feedback.py:327`, permanent until restart; inferred). "Non-empty" as success. Random exploration on live traffic ignoring task fit. Success divided by cost made free models always win (their own audit). Huge filter pile with reorders that undo each other, hence repeated re-filtering.

## 4. BlockRunAI/ClawRouter (MIT per README)

**Visibility.** `src/router/index.ts` only re-exports `@blockrun/router-core`. The working tree lacks it, but git tracks a compiled `dist/router/index.js` (read with `git show`). So rules and weights are visible; source, tests, how the tables were derived and the benchmark are not; it may differ from the pinned package.

**Decides.** 15-dimension keyword score gives 4 tiers; sigmoid confidence <0.7 means MEDIUM. Regex task type and risk. Candidates = tier's hand chain plus evidence list; drop unable ones (tools, vision, output, context x1.1; if all fail keep the chain). Hand "affinity" table per task (neutral 0.68); **keep only within 0.10 of the best affinity** (eco 0.22, premium 0.05). Score = quality .47 + capability .2 + cost .18 (min-max in pool) + speed .07 + reliability .03 + list position .05. Quality = affinity blended with measured index by freshness (30-day half-life x samples/10).

**Again/stay.** `session.ts`: session = header or hash of first user message, 30 min. Upgrade tier only, never downgrade, except SIMPLE follow-ups use a cheap model. Explicit user pin always wins. Same request hash 3 times = up one tier once. A fallback that worked becomes the pin.

**Disqualifies.** Capacity (none left = HTTP 400), user exclude list, tools, a hard-coded tool-noncompliant list, vision.

**Learning** (`outcome-memory.ts`): last 10 results per (model, tools|chat), 30 min TTL; >=3 failures and >=50% moves it to the back, never removes; all bad = unchanged. Failure = error, timeout, or empty 200. Rate-limit 60 s and overload 15 s also move to the back. Also catches 200-with-error and loop text.

**Results.** README: 57% vs 49% task completion, 6.4% lower cost per success, for V3.4 (not current V3.5); benchmark not in repo. "84% cheaper" is computed from a published workload mix.

**Useful.** (1) Quality floor relative to the best, then value score: exactly our "drop the weak". The margin is the owner's knob. (2) Demote, do not delete, with expiry: always ends with a choice. (3) Freshness-decay blending of public prior with observed data fills gaps. (4) Empty or loop answers as failures. (5) Shadow strategy logged without serving.

**Avoid.** Hand affinity tables do not scale to hundreds. In an agent tool loop the last user text stays the same, so 3 identical tool names look like a stuck user (inferred). First-message hash collides across conversations. Min-max cost depends on who else is in the pool.

## 5. starbaser/ccproxy (AGPL-3 or commercial)

**Decides.** No task routing in this checkout. First matching regex rule (host, path, model), else exact then wildcard model alias, else the provider from the key's sentinel; else 501 (`transform.py:128`). **Again:** per request. **Disqualifies:** nothing. **Learning:** none. **Results:** none. Only Gemini has fallback (`gemini_addon.py`, `config.py:256`): 3 same-model retries on 429/503/500, then a list; honours server retryDelay; >300 s halts; 120 s total budget.

**Useful.** Retry budget in wall-clock time, and a long retryDelay meaning "stop waiting". Otherwise nothing.

**Avoid.** Halting the whole chain on one model's long delay.

## Files read and not read

model-router: `__init__.py` whole (295-360, 564, 745, 816), README part; not `install.py`.
WilmerAI: categorisation service, `llm_api.py` failover, transport retry rule, default routing config and example workflow via git; not other workflow nodes or memory.
llm-router: `router.py` chain builder and key parts of dispatch, `quality_breaker.py`, `bandit.py`, `telemetry.py`, `judge*.py` parts, `redo_signal.py`, `reask_detect.py`, `eligibility*.py`, `health.py` part, `proxy/tiers.py`, docs excerpts. Not read: most of 700 modules, hooks, dynamic table builder, `response_validation.py` body (it is schema validation by name, inferred), classifier internals.
ClawRouter: `session.ts`, `outcome-memory.ts`, routing and fallback parts of `proxy.ts` (6850-7100, 7725-7870, 8370-8590), parts of compiled core. Payment code skipped.
ccproxy: README, transform route, fallback config and part of addon; not adapters, auth, inspector.

## Three strongest ideas, ranked

1. Class breaker on (task, model) with used/redo/unknown outcomes, cooldown and probe (llm-router): it turns sparse own data into a safe correction without training.
2. Relative quality floor, then value score, with every live-health signal demoting rather than removing (ClawRouter): it matches "drop the weak, pick best value, always choose".
3. Stay on the model unless the need rises, the cache is cold, or there is failure evidence, with the switch cost priced (llm-router proxy): it keeps context yet still looks again on every call.
