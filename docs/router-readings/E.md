# Reader E: six routers

Read only. Nothing was run. "Code" means I read it. "Claim" means a README or doc says it.

## 1. UncommonRoute (MIT, Python)

**How it decides (code).** Drops models with an open circuit breaker. Three signals each vote one of 4 tiers: message/tool metadata, text structure, embedding classifier. Vote weight = confidence squared x signal weight (0.55/0.45, or 0.50/0.10/0.40 when the text signal is active). If the confidence is under 0.55 (shifted by risk tolerance), go one tier up. A weak "low" becomes "mid". Hand-made floors and caps follow. Then: capability filter, constraints, a quality class filter (economy/balanced/premium, assigned from model-name substrings), and a weighted score (cost, latency, reliability, feedback, cache affinity, quality fit, bandit bonus).

**Again / stay.** Every agent step. No pin. A continuity term favours the last quality class (a hard floor only in BEST mode). A failing tool result marks step risk high (floor = balanced). Routine success marks it low. Pressure = min(0.45, tool steps/24) + min(0.35, failures/6) + 0.2 if high risk.

**Disqualifies.** No tool calling, no vision, constraint fails, superseded model, over max cost, breaker (3 failures, 60 s, then a probe).

**Unsure / nothing fits.** All signals abstain: tier 1. Quality filter empty: keep all. Capability, constraint or budget failure: raises an error.

**Answer checks.** HTTP 200 counts as success. Low token logprob confidence (<0.3) records a failure, then the same path records a success too. Same prompt again within 120 s counts as "weak". A text quality check with retry on the next model exists only for internal side tasks.

**Results (claim, vendor).** 100 held-out SWE-bench cases: 75 solved vs 74 Opus-only, $25.66 vs $54.73. Small sample, and it is the paper's "trained router".

**Useful.** (a) Read tool results to move up or down between steps; take the failure signal, ideally splitting environment errors from wrong-answer errors. (b) Uncertainty rounds up one level. (c) Scale outside-benchmark weight by sample count and confidence, capped (30 pseudo-samples), so own data can overtake it.

**Avoid.** Quality from model-name substrings. Stacks of special-case floors. The docstring's "three-strike escalation": I found no such code in the proxy.

**Files.** `decision/ensemble.py`, `signals/{metadata,structural}.py`, `router/api.py:960-1100`, `router/selector.py:287-660,748-800`, `router/quality.py:264-378`, `proxy.py:1630-1700,4035-4055,5755-5830`, `circuit_breaker.py`, `implicit_feedback.py`, README:183-200. Not read: most of proxy, learning/, feedback.py, training.

## 2. Misceo (FSL-1.1-ALv2; documents only, no source)

Nothing below can be verified.

**How it decides (claim).** Order: explicit override, open tool-loop owner, escalation pin, rules, first visible reply goes strong, manual handoff, cascade, default. Cascade: cheap model writes a full candidate. Upstream failure escalates. A structural gate rejects empty output, unnamed tool calls, unparseable arguments. An optional judge scores 0-10 (escalate below 6). Rejected: the strong model regenerates. Only the chosen answer is returned. Judge sees latest user turn, candidate and tool names.

**Again / stay.** Every eligible request. After escalation, stays strong for 3 fresh turns. The backend that opened a tool loop keeps it until the loop ends.

**Disqualifies.** Nothing about model pools; two backends.

**Unsure.** Judge fails: quality-first escalates; balanced serves the structurally valid answer; savings-first skips the judge. Tool-call answers skip the judge.

**Results.** None. They publish only a test method: strong-only, cheap-only, gate, judge; measure judge false positives and negatives against cheap-only outcomes; missing price means "unavailable".

**Useful.** (a) The precedence list, with protocol correctness above cost. (b) Cheap structural gate before any paid judge. (c) Judge-failure behaviour set by user posture. (d) Tool-loop ownership. (e) The four-arm benchmark. Change: pool of hundreds, so "strong" must be "next best eligible".

**Avoid.** Full buffering delays the first token (my inference). Structural pass is not correctness, which they say. Judge sees little context.

**Files.** README, `docs/routing-and-handoff.md`, `configuration.md`, `benchmark.md`, CHANGELOG. Not read: the rest of the docs.

## 3. NadirClaw (PolyForm Noncommercial; a rules YAML header says MIT, so treat as noncommercial)

**How it decides (code).** A local classifier gives simple/mid/complex. Modifiers: tools present can force simple to complex; 2+ reasoning markers force the reasoning model; vision and context swaps. Then an upgrade-only session cache.

**The verifier cascade is not wired into the server** (only `cascade.py` itself and tests use it). In it: rules may force escalate, force cheap, or raise the bar (never lower). Cheap answers, a verifier scores, accept at >= 0.80, else next tier (or jump to top). Top tier is not checked. Heuristic score starts at 1.0: refusal -0.7, short uncertainty -0.6, under 16 chars -0.6, under 5% of a long prompt -0.6, bad JSON -0.6. Empty = 0.

**Again / stay.** Classifies every request; keeps the higher tier for 300 s. It never comes down in that time. The timestamp is not refreshed on "kept", so an active session loses its pin 300 s after the last upgrade. Key = first 200 chars of system + first user message.

**Disqualifies.** Vision, context window, optional provider cooldown (off by default; 2 failures, 60 s; reorders only, never removes).

**Unsure / nothing fits.** Verifier error: ship cheap; 3 in a row disables checking until restart. No model has the context or vision: proceeds anyway.

**Results (claim).** RouterBench n=11,420: AUROC 0.961, 60% cheaper, 98.3% quality. The README itself says the verifier saw the strong model's answer, which production does not have. That verifier is DeBERTa; the heuristic is about 0.60. Prompt-only is about 0.62. Code about 0.65.

**Useful.** (a) Skip the checker for work types where it is known weak (code, summaries): route strong up front. Needs checker accuracy per task type. (b) Fallback list reorders unhealthy models rather than removing them. (c) Contamination audit by prompt hash.

**Avoid.** Fail-open plus a permanent kill switch. All-models-failed text and mid-stream errors sent as normal content with finish "stop".

**Files.** `cascade.py`, `heuristic_verifier.py`, `tier_config/selector.py:42-87`, `cascade_rules/profiles/default.yaml:1-90`, `routing.py:765-1219`, `server.py:80-145,1480-1600,2300-2440`, `provider_health.py`, README:92-142, MODEL_CARD:110-200. Not read: classifier internals, optimiser.

## 4. pi-model-router (MIT, TypeScript)

**How it decides (code).** Three tiers from a user profile. Order: pin, keyword rules, classifier (a decision model or LLM; "tier" question), else keyword/length heuristics. Over session budget: high becomes medium. Fallback chain per tier.

**Again / stay.** Only on new user turns; tool continuations keep the model. If the classifier is unsure (confidence < 0.25, rising to 0.55 as warm cache goes 20k to 100k tokens), the current phase's tier gets a bonus (0.5 x (0.15 to 0.30)). Before a downgrade with a warm cache (5 min TTL): stay = old model cache-read of prefix + new tokens + output; switch = new model writes the whole prefix + output. Stay if cheaper. Upgrades, rules, pins, vision, budget bypass this.

**Disqualifies.** No image input, too small a context (90% limit), rate-limit cooldown (Retry-After, default 15 s, 1 s to 900 s).

**Unsure / nothing fits.** Classifier fails: second provider, then heuristics. Empty tier: go up, then down. No pricing: cost guard off.

**Answer checks.** Errors only. A failed request moves to the next fallback; context overflow retries the same model after compaction. No quality check.

**Results.** None found.

**Useful.** (a) Stay-vs-switch cost formula; best single item here. Extend it over expected remaining turns, not one call. (b) Confidence bar to move down rises with cache size. (c) Separate continuation, steering, retry, direct (side task) from a new user turn. (d) Cooldowns from Retry-After.

**Avoid.** Substring keywords ("plan", "list", "code", "small") matched anywhere. One-call lookahead understates a long-run saving.

**Files.** `routing.ts` (all), `provider.ts:545-660,1310-1700`, `constants.ts`, README, ARCHITECTURE. Not read: rest of provider, config, commands.

## 5. WayfinderRouter (Apache-2.0, Rust)

**How it decides (code).** Hard eligibility first. Then 11 structural text features, each capped and weighted, give one score; default cut 0.01 picks local or cloud. First eligible model in the tier wins.

**Again / stay.** Each turn (system + latest user). Optional latch (off by default): score every user turn, hold the highest tier. With cooldown N, after N calmer turns step down to the current lower tier. Computed from the transcript, no server state.

**Disqualifies (13 typed reasons).** Not ready, privacy boundary, text/embeddings/image/audio/batch unsupported, context unknown, context too small, image input, tools, streaming, user excluded. Also key allowlist, budget, price ceiling.

**Unsure / nothing fits.** It fails closed: no eligible model in the tier means none; pins give 422. Delivery retries 429/5xx with breaker; failover is same tier by default, or opt-in up or down. Budget exhausted: cheapest tier or block. Latency-based ordering falls back to configured order when signals are stale.

**Answer checks.** None live. An offline judge labels cheap vs strong (may abstain), and gates (kappa >= 0.6, cross-validated lift) refuse a weak config. Shadow evidence: below 30 decisive labels keep shadowing; adopt only if the 95% interval of the quality difference is >= 0; reject if below 0 or errors > 20%.

**Results (measured by authors, honest).** RouterBench 36,497: structural skill (gap recovered minus fraction sent strong) -0.04, worse than random. Text-comparison judge: kappa -0.001 absolute, 92% abstain.

**Useful.** (a) Typed, stable exclusion reasons, applied to fallbacks too; add a last-resort relaxation order so there is always a choice. (b) Latch with decay. (c) Skill-over-random metric. (d) Evidence gate before enforcing a change.

**Avoid.** Structure as difficulty. Comparing answers for agreement as a correctness check: both can be wrong together.

**Files.** routing-core `lib.rs:712-898`, contracts `ExclusionReason`, `decision_policy.rs:390-447`, `chat_pipeline.rs:260-590`, `deployment_selection.rs:214-337`, `evidence.rs:298-560`, `canary.rs:116`, ADR-0022/0031/0037/0056/0078, benchmark reports (parts). Not read: delivery, providers, apps.

## 6. jev-router (MIT, JavaScript)

**How it decides (code).** Jev (decision API) picks an exact model from the account catalog ("cheapest that can finish in one pass"), with what/signals/not_for text per tier; 1.5 s per try, 1 retry, 3 s deadline. Policy: user phrase wins. Jev confidence < 0.3: no downgrade, upgrade capped at sonnet. Context > 20,000 tokens: no downgrade.

**Again / stay.** Only fresh user text; tool results reuse the model. Sub-agents are keyed separately (session id + first message).

**Disqualifies.** Not in the account catalog; top tier needs opt-in (extra billing). Unavailable tier: step up first, but not into the billed tier.

**Unsure.** Any failure keeps the current model (starts at opus).

**Answer checks.** None. It never reacts to failure.

**Results.** None. Comments report cache write of about 23.6k tokens on a switch to Opus and Jev latency 300-1000 ms.

**Useful.** (a) Asymmetric confidence rule: unsure may hold or rise one step, never fall. (b) Strict deadline; failure keeps current model. (c) Ask the decision model with per-option "not for" text. Change: for hundreds of models, ask about a short list only.

**Avoid.** Override regex: "on long inputs" or "with strong typing" selects a model. Fixed 20k cut ignores prices. The complexity scores are logged, not used in the choice.

**Files.** `router.mjs`, `policy.mjs`, `config.mjs`, `proxy.mjs`, `codex-proxy.mjs`, README (parts). Not read: bin, status, tests.

## Three strongest ideas, ranked

1. **Price the switch including the lost prompt cache** (pi): it turns "stay for context" into a number, and also says when coming down is worth it.
2. **Check in layers: free structural gate, then a judge only where the judge is known to work, else start strong** (Misceo, NadirClaw): the only evidence here says verifiers are weak on code and summaries, so one checker for everything will mislead.
3. **Go up at once, come down only after N calm steps** (Wayfinder latch, Misceo pin, jev's no-downgrade-when-unsure): it recovers cost without flapping, unlike NadirClaw's upgrade-only cache.
