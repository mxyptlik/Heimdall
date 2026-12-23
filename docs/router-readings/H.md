# Reader H: two gateways, one classifier router, four benchmarks

All static reading. Nothing was run. Several repos are partial snapshots (noted below), so "not found" means not in this copy.

## 1. claude-code-router (no LICENSE file in this copy)

**How it decides.** A local gateway with hand-written rules. It does not judge task difficulty or model quality. Order of precedence, first match wins: user's custom router module; a model tag placed in a Claude Code subagent prompt; per-profile rules; global rules in list order (condition, model prefix, or user JavaScript); env-var subagent model; the client's requested model; the built-in agent default; otherwise unchanged. For subagents it injects the model list and each model's human-written description into the spawn tool, so the parent LLM picks. An optional external classifier script (Jev, confidence 0.75, opt-in) is documented; the script itself is not in this copy.
**Decides again:** every request. No model stickiness. It does forward the session id as a provider cache key and header so the provider's prompt cache keeps hitting.
**Disqualifies:** unconfigured model names; disabled rules. API keys in cooldown or over limit are skipped, unless all are, then all are used anyway.
**Unsure / nothing fits:** rule scripts that fail or time out are skipped with a diagnostic. Fallback is off by default (`retryCount` 1). Modes: retry same (408/409/429/5xx) or model chain (any 4xx/5xx or network error). Honours Retry-After, else 1s doubling to 30s.
**Results:** none.
**Useful:** (a) The parent agent, which knows the subtask, labels it when spawning a subagent. For Heimdall, take that label as one signal (a task description, not a model name). (b) Keep cache identity stable per session and provider. (c) Route diagnostics and reason in response headers. (d) "All keys saturated, still try" is a good always-answer rule.
**Avoid:** first-match rules as the brain; prompt tags that steer routing (any text can inject them; here they are honoured only for matched agent traffic and configured models); falling back on every 4xx, which pays twice for a bad request.
**Read:** `packages/core/src/gateway/claude-code-router-plugin.ts:68-200,304-486,1231-1500`; `upstream/retry-policy.ts`; `upstream/executor.ts:488-510,1044-1100`; `core-runtime/responses-session-affinity.ts`; `docs/.../routing.md`. Not in copy: failure classifier, credential pool. Not read: most of executor, UI.

## 2. OrcaRouter-Lite (MIT)

**How it decides** (`model="auto"`): derive needs (tools, vision, json_mode); keep deployable models with those capabilities; drop zero-priced rows and prompts over a known context limit (only free/local models have limits, desktop only; tokens = chars/4); narrow to preferred models if any survive; apply key allowlist; rank by strategy. `balanced` (default) = 0.5 minmax(quality) + 0.5 minmax(-cost), cost = 0.3 in + 0.7 out. Quality is the Artificial Analysis index, overridable by hand, with a static table as floor. `fastest` = throughput + first-token time. Collapse dated variants of one model; top 5 become primary plus fallbacks. No task understanding at all.
**Decides again:** every request. No stickiness.
**Disqualifies:** the above; cooldown 60s (auth: at once; 429: 3 fails; 5xx/timeout: 2; bad request: 10).
**Missing data:** `balanced` drops every unscored model; if none are scored it falls back to cheapest. `quality` keeps unscored ones at the bottom. No candidate: HTTP 422/403 with the cause named. Pinned agent model missing or failing: substitute same-vendor, closest name.
**Results:** `BENCHMARK.md` says no run yet. README says auto picks the cheapest capable model, but the code default is balanced. The repo has no adaptive or learned routing, although RouterArena links it for "OrcaRouter-Adaptive".
**Useful:** capability and context gates before ranking; cooldown thresholds per error type; dedupe siblings so fallbacks are independent; static + live score merge with per-axis preservation; separate reasons for "nothing fits".
**Avoid:** dropping unscored models (fatal with our gaps); minmax over the surviving pool (one outlier or an added model changes the winner); ending with an error.
**Read:** `app/auto_routing.py` (all), `app/routes/chat.py:640-880`, `app/quality_scores.py`, `app/router_cache.py`, `app/agent_model_fallback.py`, `app/prompt_cache.py`, `packages/litellm_adapter/client.py:30-75`. Not read: desktop, UI, litellm itself.

## 3. NVIDIA llm-router (Apache-2.0, deprecated for Switchyard)

**How it decides.** Returns a model name only. Intent mode: a 1.7B LLM sees only the last message and picks one of five routes (hard_question, chit_chat, try_again, two image ones), each hard-mapped to one of three models. NN mode: CLIP embedding of the whole conversation, small net gives each model a success probability; keep those over a threshold, take the cheapest; if none, take the highest probability.
**Decides again:** every call. Nothing sticks.
**Disqualifies:** only the threshold.
**Unsure:** NN errors go to the small default model. An unknown intent name raises; the caller retries once.
**Results:** only a sample log line "system accuracy 0.891" in a training README. No benchmark.
**Useful:** "filter by predicted success bar, then cheapest, else highest probability" is a clean always-answer shape. Labels come from running every model and judging each answer. "try_again" (user says the last answer was wrong) is a good re-decide trigger.
**Avoid:** the served path uses thresholds and costs from config that default to empty, so the hard-coded 0.70/0.55/0.50 are not applied there (no config file in this copy), and it becomes plain highest probability. The name map has a duplicate key, so the short VL name maps to the text model. Judge errors are recorded as model failures.
**Read:** `functions/hf_intent_objective_fn.py`, `nn_objective_fn.py`, `router_fn.py`, `training/prepare_hf_data.py:230-290`; skimmed `nn_router.py`, `model_router.py`. Not read: demo.

## 4. RouterEval (MIT) - benchmark

**Measured:** single-turn routing on 12 datasets; scores of 8500+ models (names suggest Open LLM Leaderboard harness); pools of 3, 5, 10, 100, 1000, each all-strong, all-weak, mixed.
**Formulas:** mu = mean correctness of chosen model. Vr = mu / a fixed reference-model accuracy per dataset. Vb = mu / best single model in pool. Ep = entropy of the choice distribution. No cost.
**Baselines:** oracle, random, p-oracle mix, kNN (k=5, cosine), linear, MLP, RoBERTa cluster, multi-label classifier. 80/10/10 split.
**Cache / agents:** neither.
**Flaws:** pools are chosen by best oracle score over all data, test included. The runner stops before the large ("hard") pools. Ep is computed differently per baseline (kNN: softmax of predictions; oracle: of correctness). The A3M baseline prints accuracy as Vb and Ep. Correctness is near binary; no cost.
**Useful:** test with pool size growing to hundreds and with weak/strong/mixed pools; report against best single model, not only oracle.
**Read:** `utils.py`, `get_router_dataset.py`, `test_router.py`, `R_o`, `PRKnn-knn`, `A3M-router`. Not read: neural baselines; data absent.

## 5. RouterBench (MIT) - benchmark

**Measured:** prompts x models with recorded correctness, response and cost; per-eval mean performance and total cost.
**Formulas:** router score = p_hat x lambda - (input price + output price per token + request fee / mean response length); argmax; lambda swept from 1e-10 upward. AIQ = area under the non-decreasing hull of (cost, performance) points, extended flat to the largest cost among compared routers, divided by that cost. Oracle = a correct model per sample.
**Baselines:** each single model, oracle, kNN (k 5/10/40 in config), MLP, SVM, cascade. 70/30 split.
**Cache / agents:** neither.
**Flaws:** the cascade uses the true score as its judge (error rate only injected), with a bar at the 95th percentile. AIQ depends on which routers are compared and has no anchor at zero cost. Price is per token, so a verbose model is under-charged in the decision. Trained and tested within the same eval; the local path never passes the out-of-distribution flag to the splitter, so it is ignored there.
**Useful:** judge a router by its whole quality-cost curve. Willingness-to-pay is one way others expose "best value" to the owner. Cache every model's answer once, replay any router offline.
**Read:** `evaluate_routers.py`, `routers/*` (not mlp/svm), `utils.py:126-262`, `evaluation/AIQ.py`, config. Not read: convertors, plotting.

## 6. RouterArena (Apache-2.0) - benchmark and leaderboard

**Measured:** 8400 queries, 9 domains, 44 categories, 3 difficulties; accuracy, cost, optimality, robustness, latency.
**Formulas:** C = (log2 200 - log2 cost_per_1k) / (log2 200 - log2 0.0044). Arena = 1.1 x A x C / (0.1 A + C). Opt.Sel = share of queries where the router was correct and picked the cheapest correct model. Opt.Cost = sum cheapest-correct cost / sum router cost, over router-correct queries. Opt.Acc = router accuracy / oracle accuracy, only where some model is correct. Robustness = 1 - share of choices that flip on perturbed prompts (420).
**Baselines:** other submissions and single models such as GPT-5 (64.32). Top row: 78.59 at 82.54% accuracy and $0.67/1k, self-generated predictions re-scored by their pipeline.
**Cache / agents:** none. Single-turn.
**Good rules:** router's own LLM calls are charged; unpriced models are charged the table's highest price; failed or token-less generations score wrong; training on the set is banned. Some entries are marked as not yet counting router calls; two are withdrawn for integrity review.
**Flaws:** public fixed test set invites fitting. Optimality is measured inside each router's own pool, so it is not comparable (RouteLLM: 99.7 optimal selection at 47% accuracy). A log-cost scale with beta 0.1 is an arbitrary value rule. A choice flip is penalised even between equal models.
**Useful:** charge-the-maximum for unknown price; count router overhead; flip-rate test.
**Read:** `router_evaluation/compute_scores.py`, `llm_evaluation/run.py:631-900`, `evaluate_models.py:255-300`, `global_utils/*`, README. Not read: adapters, dataset.

## 7. TwinRouterBench (Apache-2.0) - benchmark

**Measured:** the next-call decision in multi-step work. Static: 970 step labels, 520 trajectories, 5 workloads, four tiers. Dynamic: live SWE-bench, 100 cases, real spend.
**Labels:** run a strong-model seed; lower one step's tier at a time, earlier accepted steps locked, later steps on high; execute to the end; accept only if the evaluator passes with the same step count.
**Static formulas:** step pass = pred >= gold; exact = equal; trajectory pass = every step passes; savings = 100 x N / sum(always-high), where N adds (high - pred) on passed trajectories and subtracts pred on failed ones (a failure = waste plus a full redo). Headline = mean of the four.
**Dynamic formula:** bill = real spend (input, cache read, cache write, output) + $0.60 per unresolved case; lowest total wins.
**Cache:** static: first call, any tier change from the previous step, or >3 steps since that tier means the whole prompt is a cache write; else read the prefix, write the delta. Dynamic: per-model cache state, 300s TTL, given to the router.
**Baselines:** always-high, fixed model, round robin, gold-tier oracle, a kNN and a third-party router.
**Claim (authors, own trained router):** 75/100 for $25.66 vs all-Opus 74/100 for $54.73.
**Flaws:** n=100, no intervals; the cases are the overlap of two routers' result files (18 astropy, 82 django). Zero resolved at zero spend bills $60, beating all-Opus (54.73 + 26 x 0.6 = about $70), so the penalty is far too low. "pred >= gold" assumes a higher tier always works. Same-step-count rejects valid cheaper paths. One stochastic run per label. Price, pool and label data files are not in this copy.
**Useful:** step-level labels by downgrade-and-execute; all-or-nothing per trajectory; four-bucket pricing; cache state as a router input; separate infrastructure failures from model failures.
**Read:** `main/eval/section11.py`, `main/metrics.py`, `swerouter/leaderboard/score.py`, `swerouter/pricing.py`, `cache.py`, `infra_errors.py`, `gold_tier.py`, README, `docs/DATA_GENERATION.md` (parts). Not read: harnesses, router adapters.

## How Heimdall should be tested (my inference)

1. Replay set: our own tasks of many kinds, several answers per model cached once, so any routing rule can be re-scored offline. Keep a hidden part. Never tune on public benchmarks used for reporting.
2. Baselines: always the strongest, always the cheapest capable, best single model per task kind, random in pool, oracle. A router that does not beat "best single model" has not earned its place.
3. Report success rate and cost separately, plus cost per successful task, with intervals. Treat one combined score as the owner's choice. A failure must cost at least a strong-model redo.
4. Multi-step tests with end-to-end success, not only step labels.
5. Bill four token buckets, including the cold cache after a switch and switch-backs, plus every decision-model call and its latency.
6. Stress: pools of 3 to 300; scores removed at random (must still choose, and lose gracefully); unknown price; all models cooled down; reworded prompts (flip rate); a mid-conversation task change (must re-decide) and no change (must stay).

## Three strongest ideas

1. **Multi-step evaluation with cache-aware four-bucket billing and end-to-end success** (TwinRouterBench), because it measures what Heimdall actually does, and single-prompt benchmarks cannot show whether staying or switching pays.
2. **Capability, context and per-error cooldown gates, with independent fallbacks** (OrcaRouter-Lite), because cheap, certain disqualifiers come before any guess about quality, provided unscored models are never dropped.
3. **Offline replay against honest baselines with router overhead charged and unknown prices charged at the maximum** (RouterArena, RouterBench, RouterEval), because it lets us change the value rule without new spend and stops the router flattering itself.
