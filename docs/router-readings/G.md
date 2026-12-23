# Reader G: Tokedex, vLLM semantic-router, LiteLLM, Routerly

Read statically. Nothing was run.

## 1. Artificial Analysis Tokedex (MIT)

**How it decides.** Two separate routers.
- Gateway strategies: provider limits, then each model gets a "placement" (the benchmark score for the reasoning effort this request uses), then filters, then sort. Ties keep the author's order. A strategy is data: filters on `intelligence`, `cost-per-task`, `time-per-task` or a blended price, plus one sort on up to four facts. Built-ins: in order, cheapest, highest Intelligence Index, custom (e.g. index >= 40, then cheapest cost per task).
- Effort: only measured values count (`estimated` must be false), and an ambiguous variant counts as absent. With no effort requested, the best-scoring effort is used; with a cost sort, the cheapest effort that passes.
- "Adaptive" library (in the Python package; I saw it called only by tests): two models, main and cheap. Regex and tool-name rules class each turn, then the lowest marginal cost wins: `warm_cost + (cold_cost - warm_cost)/H`, H = 4 in the shipped config I read. It can instead ask a decision model (Jev) "which model takes the next turn". Error, timeout or confidence below threshold (0.75 default, 0.5 in one config) means main.

**When it decides again.** Adaptive: every turn. State is reset after 2 h idle or a diverged transcript. Loop, degenerate or empty cheap output goes to main. Long cheap output can be regenerated on main. Gateway: a continuation stays pinned to its deployment, even at a new effort.

**Disqualifies.** Missing any fact the strategy reads; failed filter; provider limit; request feature not admitted; no credential or disabled; context window (only if the estimate works; if none fits, keeps all); adaptive: modality, window including output reserve, tier floor.

**Unsure or missing.** Gateway: a model with a missing score is never picked, and an empty result is an error. Adaptive: unmeasured price or speed models are used only when no measured one survives.

**Results.** None for routing quality found in what I read.

**Useful.**
- Score is keyed to (model, effort), and estimates are flagged and separated. Keep this, but let estimates rank at lower weight instead of dropping the model.
- Cost per benchmark task (not token price) as the cost axis: it captures verbosity and reasoning tokens. Needs a token-price fallback.
- Strategies as versioned filter/sort data, with a "why left out" view.
- Cache-aware switch cost amortised over H turns.
- Count the hidden reasoning handoff tokens in the context check, and carry old reasoning across a switch as labelled user text, never system.

**Avoid.** "Missing = excluded" leaves hundreds of models invisible. Missing price coerced to 0 (their own comment warns: the model always wins). The heuristic classifier is coding-only.

**Read.** `python/src/tokedex/engine/strategy.py:75,95,150,308`; `engine/runtime.py:3396,4319`; `engine/token_count.py:51`; `adaptive/router.py:100,184`; `adaptive/lifecycle.py:1367,1412,1471,1549`; `adaptive/jev.py:127`; `docs-website/content/gateway/router.md`. Not read: Rust, TypeScript, most of the runtime.

## 2. vLLM semantic-router (Go; file headers say Apache 2.0; the copy holds only `pkg/decision`, `pkg/selection` and website docs)

**How it decides.** Signal rules pick a "decision" (priority or confidence, optional tiers), which names candidates. `multi_factor` then runs: limits (latency, price, load), quality floor, missing-quality policy, objective. Objectives:
- weighted (default 0.25 each for quality, latency, cost, load; min-max normalised);
- lexicographic: keep models within X% of the best quality, then within Y% of the best cost, and so on;
- utility: `value_per_success * quality - cost`, only with outcome estimates.
A decision-model selector also exists: one choice over candidates with probabilities.

**Benchmarks with gaps.** A versioned index of six benchmarks in four weighted capabilities. Scores are never imputed or borrowed. The default index needs all parts; operators may define `require_coverage` or `reported_only`. Route setting: `exclude` drops unscored models; `disable_quality` (default) ignores quality for everyone if one candidate lacks it.

**When it decides again.** Session-aware wrapper, each turn. Hard locks: active tool loop, non-portable context, fewer than 1 turn. Otherwise the current model gets +0.10 stay bias (+0.35 in a tool loop) and a cache bonus; challengers pay handoff 0.05, margin 0.05, cache penalty, switch history. Idle over 300 s or a changed decision removes stickiness. A cheaper switch is held unless `remaining_turns * saving >= cache rewrite cost`. A second gate (regression streak, cooldown, max switches, observe mode) is defined; its caller is not in the copy.

**Disqualifies.** The limits, quality floor, no score, undeclared capability, unknown or too-small context/output limits, codec cannot carry the request, unpaid switch.

**Nothing fits.** Default: cheapest of all candidates (or first, or fail).

**Results.** None in the copy.

**Useful.** Lexicographic tolerance bands (a readable value rule; owner chooses it). Per-capability indexes with coverage, chosen per task. The pay-for-the-switch test. Utility rule once outcomes exist. Estimates in observe mode before apply.

**Avoid.** A missing cost or latency is dropped and weights renormalised, so unknown can beat measured. `disable_quality` lets one unscored model blind the whole pool. Require-all coverage does not work for hundreds of models. Many hand-tuned constants.

**Read.** `selection/multi_factor.go:239,407,501,698`; `multi_factor_objective.go:161,244`; `session_aware.go:40,254`; `session_aware_scoring.go`; `cache_switch_economics.go:87,119,229`; `session_switch_gate.go:102`; `candidate_requirements.go:97`; `website/docs/benchmarking/open-intelligence-index.md`.

## 3. LiteLLM (partial copy; no licence file in it)

**How it decides.** Complexity router: housekeeping calls go to the cheapest tier; keyword overrides; else classify (heuristic score with boundaries 0.15/0.35/0.60, or LLM, or Jev, or hybrid: pay for an LLM only near a boundary). Then escalation keyword, stall escalation, plan-mode floor, context-window move upward, model from the tier pool (random for a list). Last, image and health gates. Adaptive option: Beta bandit per (task type, model): `0.7*sampled_quality + 0.3*cheapness - 0.5*tier_distance`. Priors are a declared tier (0.3/0.5/0.7, +0.3 declared strength), weight 10, total capped at 200. Marked UNVALIDATED in code. QualityRouter: declared integer tier per model; round up, then down.

**No public benchmark scores** are used in the code I read.

**When it decides again.** Default: every request. `session_affinity` (off) pins for 3600 s. `user_turn` mode replays on tool traffic and reclassifies on a new human message. Pins move up on an escalation keyword. Timeout fallbacks, plan-mode, housekeeping and context escalations are deliberately not pinned. Cache-aware override is off by default.

**Disqualifies.** Context (95% buffer), no image support, no healthy deployment, budgets, tags, rate limits, plugins. Cooldown: 429, 401, 404, 408, 402, 5xx; failure-rate threshold per minute; other 4xx do not count.

**Unsure.** Classifier failure goes to fallback tier, default model or heuristic; a circuit breaker stops repeated classifier timeouts. Unknown health or window is treated as usable. The Jev path records confidence; I saw no floor there.

**Feedback.** Cheap text signals: satisfaction +alpha; misalignment, stagnation, failure +beta; loop +0.5 beta.

**Results.** None.

**Useful.** New-human-turn as the natural re-route point, tool turns held. Do not pin accidental decisions. Stall detector anchored on the newest tool call (3 repeats or errors in 6). Unknown fails open in rank but "provably fits" is required when escalating for size. Error-class-aware cooldown. Hybrid classifier.

**Avoid.** One 5,000-line class with many interacting switches. Cold start picks a random untried model on live traffic. Quality is hand-declared. Can raise when a tier is empty.

**Read.** `router_strategy/complexity_router/complexity_router.py` (selection hook, classify_and_route, pinning, soft floor, health), `stall_detector.py`, `adaptive_router/{bandit,config}.py`, `quality_router/quality_router.py`, `router_utils/cooldown_handlers.py:361,565`. Not read: router.py, cache_aware_routing (outside these folders), Switchyard, latency/cost strategies.

## 4. Routerly (AGPL-3.0: take ideas only)

**How it decides.** Hard filters: privacy, circuit breakers, budgets. A tool-loop pin (off by default) or a single candidate skips the rest. Else enabled policies run in parallel, each giving 0 to 1 per model, excludes and demotes. Weight is list position (first of N gets N). Score is the weighted mean. A policy that gives everyone the same score "abstains". Optional decision model instead: up to 10 candidates, every pair compared, wins summed; below 0.5 confidence the mean is used. Demoted models rank last. Argmax; ties random.

**No benchmarks.** Quality comes from an LLM or decision model reading operator guidance.

**When it decides again.** Every request. Optional tool-loop pin, 1 h; new user turn re-scores. The LLM policy can see the last 5 choices.

**Disqualifies.** Privacy mismatch; open breaker or cooldown (30 s; model lockout 300 s); budget or rate limit; missing tools, vision, JSON, streaming, audio (only if declared false); prompt over window; 3 consecutive errors within 120 s; error rate >= 0.9 (decayed, half-life 5 min); outside the matched intent.

**Nothing fits.** Breakers: the closest-to-recovery model is still used. Intent-model excludes are ignored if they would empty the pool. But privacy, budget or policy excludes can throw.

**Results.** README, by the author, April 2026: versus Sonnet 4.6, MMLU 83.5 vs 86.5 (cost -20%), HumanEval 95 vs 97 (-17%), BIRD 49.5 vs 55.5 (-6%). 10 seeds of 20 questions, one baseline, version not recorded. Poor trade.

**Useful.** Ignore signals that do not separate candidates. "Yielding" excludes: soft filters that step aside. Demote as a third state besides keep and exclude. Show the decision model measured signals as words plus numbers, with a confidence floor and deterministic backup. Never-empty breaker filter. Recorded reason per exclusion.

**Avoid.** No data gives best score (latency, health, unknown window = 1.0). Position-derived weights. Pairwise judging grows quadratically. Random pick when all abstain.

**Read.** `packages/service/src/modules/routing/router.ts:96,299,439,528`; `ranking/{index,decision-model}.ts`; `policies/{capability,context,cheapest,health,performance,scoring,decision,semantic-intent}.ts`; `routingMemoryStore.ts`; `../resilience/{filter,store}.ts`. Not read: call-config, orchestrator, other policies in full, UI.

## Top three ideas

1. **Switch only when it pays** (semantic-router, Tokedex): comparing remaining-turn savings with cache rewrite cost lets Heimdall re-check every turn without losing context for nothing.
2. **Measured score per (model, effort) per capability, with coverage and an estimated flag** (Tokedex, semantic-router): it is the honest base for gappy benchmarks, provided Heimdall adds a lower-trust fallback ladder instead of excluding.
3. **Filters in three strengths (hard, yielding, demote) with a logged reason** (Routerly): many disqualifiers can coexist and the pool still never ends empty.

Note for the owner: all four let some path end in an error or treat missing data badly. None meets "always choose, never reward unknown" as it stands.
