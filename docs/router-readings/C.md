# Reader C report

Routers: PandaOrchestrator, semantic-router, kalibr-sdk-python, SmarterRouter, xrouter-llm. All read statically. Nothing was run.

## 1. PandaOrchestrator (MIT)

**How it decides**
1. A small custom model reads the task text. It gives category, a difficulty distribution (1-10), needed skills, flags and expected output tokens.
2. Hard filters (below).
3. Success estimate, one of two ways.
   - 9 models with graded attempts: a logistic "success head" per model plus a shared part, 16 bootstraps, per-model Platt calibration. `P` uses the mean. `P_lower` = Platt(mean - 1.0 x bootstrap sd). Decisions use `P_lower`.
   - All other models: an IRT formula from skill cards (z = task-weighted skill minus 0.5 x weighted shortfall; P = sigmoid(1.2(z - difficulty)), taken at the 75th percentile difficulty). Minus a logit penalty by evidence quality (verified 0, benchmark-informed 0.5, estimated 1.0, +0.5 if free or local). Then re-centred on the covered models for this task, shrunk 0.5 to their median, and capped at the best covered model.
   - Short, ambiguous requests (under 12 words) have difficulty widened toward the average, never lowered.
   - A card with a missing skill gets (mean of known - 0.5), with bigger uncertainty.
4. Expected cost E = c + (1 - P_lower) x (c_next + $0.02). c_next is the cost of the likeliest other model.
5. Mode:
   - `max_utility` (default): P_lower - 0.3 x E/max(E). Latency weight is 0.
   - `cheapest_above_threshold`: lowest E among P_lower >= 0.5. If none, highest P_lower ("relaxed").
   - `max_quality`: highest P_lower; within 0.01, cheaper.
   - Then a cheaper model replaces the pick if both P and P_lower are within 0.05.
   - A $0 model may win only within 0.05 of the best paid one.

**Ladder.** It picks the ordered pair (a, b) that maximises `Pa + (1-Pa) x P(b | a failed) - 3.0 x (ca + (1-Pa) x cb)`, then a third greedily. `P(b | a failed)` shifts b's logit by the measured difference between "b passes when a failed" and "b passes", with smoothing. Failures are not assumed independent.

**After a failure** (the caller reports it)
- Difficulty is updated: prior x P(fail).
- Failed models are dropped and the correlation shift is applied.
- The previous ladder is followed.
- It never goes to a model weaker (mean skill) than one that failed. If nothing is stronger, it takes the strongest left.

**When it decides again.** Every call is fresh. There is no session stickiness. Only an escalation reuses the cached task profile.

**Disqualifiers.** Failed; excluded; local-only; required feature missing; tools or vision needed; input x 1.2 over context (output not counted); max cost; max latency; superseded by a newer card that is also eligible and no pricier. Each rejection is returned with its reason. There is no health or rate-limit check.

**Unsure or nothing fits.** `floor` 0.55 only sets a `low_confidence` flag. If everything is filtered, the choice is `None`. That breaks Heimdall's "always choose".

**Results** (author's own; 150 held-out tasks, 9 models, per 100 tasks, LLM judge)

| Policy | Success | Cost |
|---|---|---|
| Single pick, max_utility | 77.3 | $0.99 |
| Single pick, max_quality | 82.0 | $1.20 |
| Single pick, cheapest | 74.0 | $0.74 |
| Ladder, 2 attempts | 88.7 [83.3, 93.3] | $0.88 |
| Ladder, 3 attempts | 92.0 | $1.23 |
| Always gpt-6.1-sol | 79.3 | $1.11 |
| Oracle | 94.0 | $0.56 |

Weaknesses:
- The failure signal in the cascade is the judge's own label, so detection is perfect.
- Tasks are single-turn with no tools, so this is not agent work.
- The default single pick does not beat the best single model beyond noise.
- The gold set was viewed across several policy revisions (v4.0 to v4.3), despite "nothing was tuned on it".
- I saw no fixed "cheap then strong" baseline to compare with the ladder.
- The calibrated P is about 0.55 even for trivial questions (their own admission).
- `artifacts/` and the card JSON files are not in this checkout, so nothing can be re-checked.

**Useful**
- Return every rejected model with its reason.
- Cost including the price of failing. Keep the formula; the value rule stays the owner's choice.
- Lower bound for deciding, mean for display.
- A missing-data ladder: own outcomes, then benchmark prior mapped onto the outcome scale and penalised by provenance. Ask a decision-model API for the difficulty and skill profile instead of training one. Relax the "never above the best tested" cap, or new models starve.
- Failure-correlation offsets for the retry choice. These need paired outcomes, so use same-family defaults at first.
- "Never step down after a failure".
- Calibration can be shipped off when it hurts routing: in v3, calibrated probabilities made every threshold pick the strongest model.

**Avoid**
- `E/max(E)` makes the trade-off depend on the most expensive model in the pool (my inference). That is bad with hundreds of models.
- Exploration is off by default. If turned on, it samples from all candidates after the escalation rules, so it can step down (inference from the code).
- Escalation applies both the raised difficulty and the correlation shift, which may count one failure twice (inference).

**Files.** `panda_router/router_v4/policy.py:81-179`; `router_v4/success.py:31-134`; `matcher/policy.py:204-272, 316-445`; `matcher/core.py`; `matcher/cards.py:101`; `scripts/outcomes/train_success_head.py:137`; `scripts/eval/v4_eval.py:1-330`; `eval_reports/v4/REPORT.md`; `RESULTS.md`; `serve/router.py`, `serve/store.py`. Not read: profiler model, training and data generation, `heuristic.py`, MCP internals.

## 2. semantic-router (MIT)

It is an intent router, not a model picker.

**Decides.** Embedding mode: take the 5 nearest example utterances, average the score per route, take the top. Decision mode: one call to a `/v1/systemone` model (Jev or a copy) returns a probability per route. An optional calibrator (Platt or isotonic) turns scores into P(correct) and never reorders. `Chain` asks routers in order and stops at the first confident one. `Merge` takes a weighted mean.

**Again / stays.** Stateless. No stickiness.

**Disqualifies.** Only a confidence threshold.

**Unsure.** It returns no route. Heimdall cannot.

**Results** (authors; CLINC150, 15 intents, 600 test queries). Jev 99.3% top-1, ECE 0.017. OpenAI embeddings 97.3%. `Merge` 98.3% end-to-end. The index-first chain answered 66.8% from the index alone. ECE before fitting was 0.15-0.33, after it at most 0.06. The task is small and clean, so it says little about model choice.

**Useful**
- `Chain`: a cheap embedding task classifier first, the decision-model API only when unsure. The last stage must always answer.
- Calibrate any decision model's confidence on our labels before trusting a threshold. This also keeps the decision model swappable.
- If the calibration slope is not positive, it falls back to the base rate. That is a good guard.
- Use it to classify the task type, not to choose among hundreds of models.

**Avoid.** Raw similarity read as confidence. Fitting on stored examples (they match themselves).

**Files.** `routers/base.py:154-260`, `routers/compose.py:14-105`, `routers/indexed.py:340-464`, `routers/decision.py`, `calibration.py`, `docs/user-guide/concepts/benchmarks.md`. Not read: index backends, encoders.

## 3. kalibr-sdk-python (Apache-2.0)

**Decides.** The choice is **not in this repository**. The client posts goal, candidate models and session id to a hosted `/api/v1/routing/decide`. The README says Thompson sampling on real outcomes; the code cannot confirm it. Client-visible settings: exploration 0.1, 20 samples before exploiting, rollback at 0.3, staleness 7 days. If the service fails, the first registered model is used. If the call fails, it tries the other models in registration order.

**Again / stays.** It asks on every call. "Session escalation" exists only as a flag from the server.

**Disqualifies.** Nothing visible in the client.

**Unsure.** Falls back to the first path. A quality judge fails open.

**Results.** None found.

**Useful**
- A fixed list of failure categories (timeout, rate_limited, context_exceeded, tool_error, malformed_output, and so on). Attribute them separately, so an outage does not count as low skill.
- `context_exceeded` and `rate_limited` switch model at once instead of retrying.
- Cheap structural checks per task kind (does the code parse) as outcome signals.
- Outcomes keyed by trace id, with a separate pipeline id.

**Avoid**
- With no scorer, success is guessed from length, formatting and finish reason, then learned from. Long and neat counts as good.
- The healing path removes the caller's system messages and replaces them with a repair prompt (`router.py:880-882`), although the README says originals are not modified. For agents this is severe.
- Silent fallback ignores whether the next model can do the job.

**Files.** `kalibr/router.py:148-550, 757-1110, 1447-1600`; `kalibr/intelligence.py:90-265, 431-500`. Not read: tracing, CLI, adapters, voice.

## 4. SmarterRouter (MIT)

**Decides** (for local Ollama models)
1. A cached routing decision is returned if the prompt hash or embedding is close enough.
2. Include/exclude name filter.
3. Optionally an LLM picks from a list of benchmark scores (confidence hard-coded 0.9).
4. Otherwise keyword counts give category weights and a complexity value.
5. Score = benchmark x1.5 + Elo x1 + name guess x0.4 + own profiling x0.8. The dominant category is x20 when data exists. Then size bonuses, -10 per billion parameters under a minimum size, speed, user feedback, and a penalty for being picked often.
6. Modality filter (restores all models if it empties the pool).
7. With a dominant category, keep models within 85% of the best and take the top total.

**Again / stays.** Per request. Stickiness is only the similar-prompt cache.

**Disqualifies.** Name filters and modality. A circuit breaker (5 failures, 60 s; quota 1 h) guards backend calls, but selection does not consult it.

**Unsure.** First model in the list. On call failure it tries all others in listing order, not score order.

**Results.** None found.

**Useful**
- Profile each new model with a few judged prompts per category, with a quick screen first. By API this fills benchmark gaps, at a cost.
- A longer breaker timeout for quota errors than for other errors.

**Avoid**
- The "85% in category" filter reads the **name-based guess**, not the benchmarks (`router.py:1389, 1811`).
- Benchmarks are matched to models by name substrings, so a model can inherit another's scores.
- The decision cache is checked first and keyed on prompt text, so tools or vision needs can be skipped.
- Dozens of hand-set additive weights.

**Files.** `router/router.py:1103-1408, 1441-2208`; `api/chat.py:281-400`; `circuit_breaker.py:1-120`; `backends/resilience.py:25-70`. Not read: VRAM, providers, most of profiler and judge.

## 5. xrouter-llm (Xagent Source License: not open source, restricts hosted multi-tenant use; take ideas only)

**Decides.** It predicts `P(complete) = logistic(capability, difficulty)`. Difficulty is a ridge regression on a prompt embedding, trained on pass rates. Capability is the mean of GPQA Diamond and LiveCodeBench, whichever exist. Among models with P >= 0.7 (service default), take the cheapest (then latency, then higher P). If none, take the cheapest within 0.05 of the best P. Optional fusion sets assume independence: 1 - product(1 - p).

**Again / stays.** Per request. No stickiness.

**Disqualifies.** A modality preference only, ignored if nothing matches. No context or tools check. Unknown model ids raise an error.

**Unsure.** The 0.05 fallback. A model with no benchmarks gets the training mean. It always chooses, unless the pool is empty.

**Results.** The README claims 53.2% lower cost and +1.9 points completion. I found no baseline or report behind it in README or AGENTS.md. AGENTS.md reports held-out completion of about 0.61-0.67 and ECE about 0.022.

**Useful**
- The below-threshold fallback: "cheapest within a margin of the best", not "the priciest". It is one candidate for the owner's value rule.
- Separating task difficulty from model ability lets a new model work from benchmarks alone. Heimdall needs ability **per task type**.
- Evaluate on predicted cost, not realised cost, to avoid leakage.
- Time-of-day price overrides.

**Avoid**
- One ability number means every prompt ranks models in the same order. It is not task-specific.
- `docs/algorithm.md` says the fallback is highest quality; the code does otherwise.
- The computed utility and `lambda_cost` do not affect selection.

**Files.** `policy.py:46-100`, `irt_router.py:1-255`, `serving.py`, `router.py`, part of `prompt_conditioned_irt.py`, parts of `AGENTS.md`, `LICENSE:1-60`. Not read: evaluation internals, encoders, server, store.

## Three strongest ideas, ranked

1. **Failure-aware choice and retry (Panda):** price the chance of failing, pick the fallback by "passes when the first one failed", and never step down, because agents do retry and failures are correlated.
2. **A penalised, provenance-aware prior on the same scale as real outcomes (Panda, with xrouter's cold start):** it lets hundreds of thinly measured models be compared and still ends in a choice.
3. **Cheap classifier first, decision-model API only when unsure, both calibrated (semantic-router):** it cuts decision cost and latency and keeps the decision model swappable.

Gap: none of these five keeps a task on one model while also re-checking during the conversation. Heimdall must take that from elsewhere or design it.
