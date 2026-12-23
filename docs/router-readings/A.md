# Reading A: RouteLLM, AvengersPro, MTRouter, Router-R1, TinyRouter, HM-Router

All of this comes from reading the code. Nothing was run. All result numbers are the authors' own. No repo has an independent reproduction.

## 1. RouteLLM (Apache-2.0)

**Decides.** Two models only, "strong" and "weak". A scorer estimates P(strong wins). If it is >= the caller's threshold, use strong. The threshold travels in the model name (`router-mf-0.116`). Scorers:
- `mf`: the text embedding times a learned per-model vector (64 known ids).
- `sw_ranking`: re-fits Elo at query time. Each arena battle is weighted 10*10^(similarity/max similarity). Models are first grouped into 10 Elo tiers.
- `bert`, `causal_llm`: classifiers.

The threshold is calibrated as a quantile: "send X% of traffic to strong".

**Re-decides.** Every call, on the last message only. No stickiness. The code comment says the routers were trained on first turns only.

**Disqualifies.** Nothing. No price, context or tool check.

**Unsure.** `causal_llm` with unparsable output goes to strong. An embedding failure just raises. A model outside `MODEL_IDS` is a KeyError.

**Results.** README: up to 85% cheaper at 95% of GPT-4 on MT Bench, and over 40% cheaper than commercial routers. Old pair (GPT-4 and Mixtral). The claim that it transfers to other pairs is not tested by anything I read.

**Useful.**
- Calibrate a dial as "share of traffic", on your own traffic. Raw score scales mean nothing. For many models, use it for "how often may we pay up".
- Tiering: pool sparse models into rating tiers so each has evidence. Make tiers per task type, not global.
- Similarity-weighted ratings give task-specific scores without training. It needs pairwise data and is costly per call, so precompute per cluster.
- Metric: the share of paid-up calls needed to recover 20/50/80% of the quality gap, against random.

**Avoid.**
- The server types `tools` as flat str/int/float values (`openai_server.py:86`), so real tool schemas would fail validation.
- `calibrate_threshold.py:38` passes `routed_pair=None`, which the Controller does not accept. The `generate` task is broken.

**Read.** `controller.py:93-115`, `routers/routers.py:32-206`, `matrix_factorization/model.py`, `similarity_weighted/utils.py`, calibrate, server, parts of evals. Not read: training and response-generation scripts.

## 2. AvengersPro (README says MIT; I saw no LICENSE file)

**Decides.**
1. Embed the query (text-embedding-3-large, truncated at 7500 tokens), L2-normalise.
2. Offline: k-means, 32 clusters (README says 25).
3. Per cluster and model: score = 0.7 * min-max accuracy + 0.3 * (1 - cost/max cost).
4. Online: take the top_k nearest clusters (default 1), weight them by softmax(-9 * cosine distance), add up weight/(rank+1), take the top model.

**Re-decides.** Per query. No conversation concept.

**Disqualifies.** A hand-made exclude list. `min_accuracy` only sets the score to 0, so the model stays in the ranking. `budget_limit` is validated but never used in selection. Pareto models are computed but not used to choose.

**Missing data.** Handled badly.
- A null score becomes 0.0, a failure (`simple_cluster_router.py:134`).
- A row lacking any model is dropped (`:228`).
- A missing cost becomes 0.0, so unpriced models look free (`balance_cluster_router.py:104`).

**Results.** 6 benchmarks, 8 models, 70/30 split inside the same benchmarks. Average 66.66 at alpha=1 against 62.25 for the best single model (GPT-5-medium). Matches it at 27% less cost. Weaknesses: clusters mostly recognise which benchmark a query came from, and there is no unseen domain. The README footnote claims a 7% gain at alpha=0.25, but its table shows 51.56, below 62.25.

**Useful.**
- Cluster, then per-cluster quality and cost: a cheap, CPU-only way to turn public per-question results into task-specific priors. It must keep gaps as "unknown" with a sample count and shrink toward broader priors.
- Blending several nearby clusters softens boundary errors. Blend scores, not reciprocal ranks, which throw away margins.
- One alpha dial gives the owner a curve to choose from. This is how they express best value: a weighted sum, normalised within the cluster.

**Avoid.** The three missing-data rules above. Min-max inside a cluster makes a 1-point gap look like a 100-point gap.

**Read.** `simple_cluster_router.py:104-240, 358-575`, `balance_cluster_router.py:60-400`, config, README. Not read: ablation code (grep only).

## 3. MTRouter (MIT)

**Decides.** Per turn:
1. A history embedding (task block kept first, then recent turns, 8192 tokens, Qwen3-0.6B).
2. A model embedding built from context limit, output limit, prices and cutoff, plus a small per-model residual that starts at zero.
3. An MLP predicts the episode's final score for each model. Take the argmax.

The default cost lambda is **0.0** (`training.yaml:57`), despite "cost-aware". The optional AEC target subtracts penalties for later tool and format errors.

It also has a rule baseline: step 1 goes to strong; a tool error goes to strong; past 2/3 of max steps goes to the value model; otherwise a random cheap model.

**Re-decides.** Every turn. No stickiness and no cache cost.

**Disqualifies.** Nothing in advance. A context overflow error retries on a configured fallback model.

**Unsure.** No Q-function means random choice. In the cluster baseline, an unknown model gets Q=0, and a cell with no data gets score 0 and cost 0 (`cluster_q.py:323-334`).

**Results.** ScienceWorld 53.8 against GPT-5 48.4, at $5.7 against $13.9. HLE 26.0 against 25.1, at 43% less. Two benchmarks, their own collected trajectories. The HLE margin is small and I saw no intervals. The learned router is built only inside the collection scripts; the CLI `-r` accepts none, roulette or interleaving, though the README shows `-r learned`.

**Useful.**
- Re-look triggers that cost nothing: tool error, parse or validation error, returncode 1, step count. For us they should allow a re-look of a sticky choice, with a switching cost, not jump to one fixed model.
- Describe a model by metadata plus a residual that starts at zero. A new model gets a sensible prior from day one. Without training, do the same as prior-from-metadata plus a learned correction.
- Log the propensity of every exploratory choice from the start. It is needed to evaluate later policies.
- Use error events as free weak labels (AEC), weighted more when late.
- Keep the task statement plus recent turns when summarising history for the decider.

**Avoid.** Crediting every turn's model with the episode's final outcome confuses who did what. String-matching "Error:" will misfire on code tasks.

**Read.** `routers/base.py`, `routers/heuristic.py:215-310`, `research/routers/learned.py`, `llmrouter.py`, `cluster_q.py:268-385`, `model_encoder.py`, DESIGN.md, config. Not read: training internals, agents, environments.

## 4. Router-R1 (Apache-2.0)

**Decides.** An RL-trained LLM loops for up to 4 turns (`infer_vllm.py` allows about 5). It writes `<search>Model-Name: sub-question</search>`, gets that model's answer back, then answers or asks another. It chooses from free-text model descriptions in the prompt. Names map to endpoints by substring rules.

Reward = (answer F1 or EM + format) * (1 - cost_coe) + cheapness * cost_coe, only when the answer scores above 0. Cheapness is completion tokens times price, square-rooted and scaled by the 5th-95th percentiles of the last 1000. `cost_coe` defaults to **0**.

**Re-decides.** Each sub-question.

**Disqualifies.** Only unknown names.

**Unsure or failing.** An unknown name or API error returns `<information>None</information>` and the loop continues. On the last turn no routing is done. There can be no answer at all. The client retries up to 500 times.

**Results.** The repo gives no numbers (QA tasks; see the paper). In MTRouter's table it scores 42.1 and 24.2, at high cost.

**Useful.** Very little. Training needs GPUs. Two small points: scale cost by rolling percentiles so outliers do not swamp it; a failed call should become a signal that leads to another choice.

**Avoid.**
- `split(":")[1]` cuts any query containing a second colon (`route_service.py:174`).
- Substring name matching.
- Cost ignores prompt tokens.
- Hand-written model blurbs do not scale to hundreds of models.

**Read.** `route_service.py`, `generation.py:223-470`, `main_ppo.py:56-110, 212-258`, `qa_em.py:122-170`, `infer_vllm.py`. Not read: the vendored verl framework.

## 5. TinyRouter (no licence file seen, so treat as not reusable)

**Decides.** Up to 5 turns. A frozen 0.6B encoder reads the query plus prior outputs. A linear head (trained by CMA-ES) takes the argmax of a model (3) and, separately, of a role (Thinker, Worker, Verifier). A Verifier ACCEPT after some Worker output stops the loop. The final answer is the last Worker output.

**Re-decides.** Every turn.

**Disqualifies.** Nothing. **Unsure:** zero weights give a uniform policy; there is no confidence rule.

**Results.** 120 held-out questions per task. Math 0.792, against 0.794 for the best single model and 0.792 for random. MMLU 0.925 against 0.922. The gain is only across the two tasks (average 0.858 against 0.835). The authors say so plainly. A prompted "conductor" scored 0.917 on math, but by using one model in several steps (extra compute), not by routing.

**Useful** (the best part is the measuring, not the router).
- Oracle-ceiling check: before tuning, ask how much a perfect router could gain. Pick the best model on half of repeated samples and score it on the other half, which removes the lucky-max bias. Put bootstrap intervals on the gap. Run it per task type, to learn where routing is worth anything and which pool members are redundant.
- "Best of any model" overstates what a single pick can reach.
- Keep training reward and reported correctness separate. Audit the grader: an extraction bug once gave a fake 0.55 on MMLU.

**Avoid.** A router with no headroom looks like random. Repeats are costly, so sample them.

**Read.** `coordinator/policy.py`, `head.py`, `orchestration/session.py`, `oracle_ceiling.py:1-230, 487-540`, diagnostic and Fugu result docs, README. Not read: optimiser, GRPO, dataset and grader code.

## 6. HM-Router (no licence file seen)

**Decides.** Over (model, harness) pairs. Score = a linear layer over LN(u_m*q), LN(u_h*q) and LN(u_m*u_h*q). q is the query embedding (Qwen3-Embedding-8B) projected to 32 dims. u_m = a learned id vector plus "behaviour" features: the success-weighted mean embedding of training queries, success rate and support. u_h is the same plus an embedding of a written harness description. Take the argmax. No cost at all.

**Re-decides.** Once per task. **Disqualifies.** Nothing. **Unsure.** Always the argmax.

**Results.** 12 agent benchmarks, 293 routes, 5 seeds, 70/30. Oracle-normalised mean 0.739, against 0.666 for Avengers (16 clusters, no cost) and 0.496 for random. Weaknesses: every test route was also seen in training, so the README's claim about unseen combinations is not tested by this code. Models are trained per benchmark. There is no best-single-route baseline, and no validation split is visible for the fixed settings.

**Useful.**
- The harness (agent) changes which model is best. For us, the calling agent, its system prompt and tools are a routing feature.
- Factoring into model effect + agent effect + interaction lets sparse pairs borrow evidence. Do it as simple shrinkage statistics, with no GPU.
- Structured descriptions with fixed fields (interface, tools, loop, autonomy, speciality) are good input for classifying the calling agent, and for an API decision model.
- The dataset (per-query accuracy for model+harness) is a possible public prior. Check provenance and licences first.

**Avoid.** Normalising by the oracle makes numbers look higher than raw accuracy.

**Read.** `hm_router.py:1-175` and the harness descriptions, `run.py`, `data.py`, `baselines.py`, README. The CSVs: first lines only.

## Across all six

None has a real "stay on the same model" rule, prices a cache loss when switching, or has a solid set of disqualifiers (context length, tool support, modality). None guarantees a choice through a fallback ladder for missing data. Heimdall has to design these itself.

## Three strongest ideas, ranked

1. **Oracle-ceiling measurement with split-half selection and intervals (TinyRouter)**: it says, per task type, whether routing or a pool change can help at all, and stops us tuning on noise.
2. **Task-clustered priors from public per-question results (AvengersPro, with HM-Router's shared model and agent effects)**: task-specific scores on a small CPU, as long as gaps are kept as unknown and shrunk toward broader priors, never scored 0 or priced free.
3. **Cheap event triggers for looking again (MTRouter)**: tool and format errors and step position say when a sticky choice deserves review without paying for a decision every turn.
