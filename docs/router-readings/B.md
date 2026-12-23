# Reader B report

Read-only. Nothing from any repo was run. "Code" = seen in source. "Claims" = README or docs. "Infer" = my reading.

## 1. SaveRouter (MIT)

**Decides.** (1) Put the query in a group: a benchmark task label predicted by logistic regression (used only if fit >= 0.8), else k-means (4 to 32 clusters). (2) Ridge prior for quality of each (group, model) from group + model effects. (3) Shrink: (sum + 40 x prior) / (n + 40). (4) Add 2.0 x a per-model ridge correction from query text, trained on leave-one-out residuals, only if the model has >= 8 observations. (5) `route()`: best score with cost <= max_cost.

**Collecting data.** K=4 models per training query. Untried-in-group first, else mean + 0.35 x sqrt(ln(group n + 1) / model n).

**Again / stays.** No conversation concept.

**Disqualifies.** Unavailable, or over the cost cap.

**Unsure / missing.** Nothing under cap: take the cheapest available. Model with no cost: 1.05 x the dearest known. Few observations: prior only. No model available: raises.

**Results (their own).** 33-41% of training feedback used. Cost at best-single quality: 0.23 (LLMRouterBench), 0.68 (RouterBench), 0.78 (MMR), 0.94 (Mixinstruct, pays back later than 1M requests). Weak: one seed, per-benchmark tuning, and the evaluator picks the best operating point from hundreds of policies using test outcomes (hindsight). The paper evaluator does not call `route()`.

**Useful.**
- Shrinkage from a prior to own data. Every (task, model) pair always has a number. Use public benchmarks as the prior and count them as a small number of pseudo-observations.
- Pessimistic fill for unknown cost. Use the same for price; prices are usually known.
- Explore bonus for under-observed models. Apply only to safe traffic.
- Leave-one-out residuals, later.

**Avoid.** Assumes any chosen (query, model) pair can be run and graded on a 0-1 scale. The prior is fit from that data, not from public scores.

**Read.** `saverouter/router.py:66-253`, `supervision.py:17-160`, `grouping.py:65-76`, `evaluation.py:80-141`, `metrics.py`, `reference.py`, `pipeline.py`. Not read: benchmark loaders, embeddings, tests, site.

## 2. RouteFM (Apache-2.0)

**Decides.** A pretrained network. Input per anonymous model: at least one (query, score 0-1, cost) example. Costs are log1p then min-max scaled over the pool. It predicts score and relative cost per model. Choice = highest score. **Cost is ignored** (`predict.py:140-145`). Needs >= 2 models.

**Again / stays.** Each query independent.

**Disqualifies.** Nothing. A model with no example is an error.

**Unsure / missing.** No confidence output used. Errors on bad input.

**Results (their own).** Claims +2.23 points over the best non-RouteFM baseline on held-out MMR-Bench with 8 examples per model. Model card table: 0.732 (K=8) to 0.761. The repo's fixed split is admitted to be post-selected.

**Useful.**
- A model can be described by its behaviour on a few examples, not its name. For Heimdall: keep a small fixed probe set per task type, run a new model on it, and compare. It could be done with stored results plus a decision model by API, not this network (needs torch and local embedder; CPU is supported but that is running a model locally).

**Avoid.** The LLMRouter adapter needs the *same* queries scored by *all* candidates, and silently gives cost 0 if there are no token columns (`context.py:62,136`). With hundreds of gappy models the first fails.

**Read.** `api.py`, `predict.py`, model card, README, config fields in `models/routefm.py`. Not read: network forward pass, training, sampler in detail.

## 3. best-route-llm (MIT)

**Decides.** Arms are (model, best-of-n for n=1..5) plus one large model. A DeBERTa has one head per small arm, trained to predict the chance that the arm matches the large model's quality (share of sample pairs where small >= large - t). Rule (in `results_interpretation.ipynb`, in git but absent from the working copy): confidence = p(match) - p(not). Keep arms with confidence >= threshold, take the **cheapest**; none, take the large model. Best-of-n cost = prompt once + n outputs.

**Again / stays.** Never. **Disqualifies.** Confidence below threshold. **Unsure.** Large model.

**Results.** No numbers in the README. The notebook sweeps 21 thresholds on test data.

**Useful.**
- "Good enough relative to a reference model" as the label, then cheapest passing. One reported form of best-value. For Heimdall: store P(match reference) per task type, not a neural head.
- Always-defined fallback (the reference model).
- A cheaper model sampled n times is a separate candidate. Only worth it where output can be checked.

**Avoid.** Fixed pool, one head per model: adding a model means retraining. Hard-coded price table; an unlisted model gets no cost and crashes. `--inference_mode bubble/full` is accepted but never used.

**Read.** `ranker.py:79-258`, `data.py`, `train_router.py:268-312,478`, README, two notebooks via `git show`. Not read: trainer internals, response generation.

## 4. PRISM (MIT)

It routes on **privacy**, not quality: cloud, edge, or collaborative.

**Decides.** NER entities, risk = sum of type weights (person 0.9, card 0.95). Below 0.5: all entities non-sensitive. Above, if the text has "I/my/we...", all are sensitive. A tiny net takes [risk/5, 10-slot mask] and takes argmax of three paths. Collaborative: add noise to entities (epsilon 2.0), cloud writes a sketch, edge model finishes.

**Again / stays.** Per prompt. **Disqualifies.** Only the path choice. **Unsure.** No confidence threshold. Missing checkpoint raises.

**Results (claimed).** Quality 6.88 vs cloud-only 8.14, time 7.9 s vs 5.1 s. Training data are 160 prompts labelled by domain, much of it regenerated, so the net learns a fixed rule.

**Useful.** Privacy as a disqualifier: a sensitive request removes providers not cleared for it. Use simple rules, not the net, and no local model.

**Avoid.** **Fails open**: if NER throws, it returns no entities, risk 0 (`edge_detection.py:115`). No first-person word means nothing is protected. A rule learned by a net is harder to audit than the rule.

**Read.** `edge_detection.py`, `soft_gating.py`, train and data scripts, `prism_pipeline.py:139-335`. Not read: LDP internals, sketch and edge generation, xlsx files, paper.

## 5. LLMRouter (MIT): a research library

One interface, `route_single`, returns a model name. Almost all learned methods need offline data with every model scored on the same queries.

- **KNN, SVM, MLP**: label = top-performance model per query, on an embedding. Cost ignored (`knnrouter/router.py:60`).
- **Matrix factorisation**: argmax of query-model dot score. **Elo**: one global winner; ignores the query.
- **Hybrid**: score >= 0.5 gives small, else large. **CausalLM, Router-R1**: an LLM writes the model name (local vLLM).
- **Graph, PersonalizedRouter, GMT, TSRouter**: graph networks. Personalized uses label = preference x quality - (1 - preference) x cost. TSRouter also picks input modality; cost weight default 0. GMT uses query id 0 as a stand-in (not real).
- **RouterDC**: contrastive query/model encoder. Not read beyond `route_single`.
- **AutoMix**: small model answers, self-checks; below a threshold, call the large one. **MHLC (gnosis)**: same idea from hidden states; needs a local model. Their table: 71.5 vs 72.3 quality with 52.7% sent to the large model.
- **RACER**: two models, a token budget, **samples** from the probability.
- **Multi-round (KNN/LLM)**: split into sub-questions, route each, merge. **Largest/smallest**: by parameter count.
- **custom_routers**: *llmjudge* (small or large by an API judge; on error, large); *taskaware* (judge gives task + simple/complex, table lookup; keyword fallback always says "coding"); *threshold* and *random*; *routefm* (see 2); *fusion_gate* (difficulty = 0.4 length + 0.35 code/math + 0.25 multi-part; >= 0.5 full panel, >= 0.3 cheap panel, else cheapest; panel scored 0.8 empirical + 0.2 prior; over cost cap, cheapest). Its results are admittedly **mock** data.

**Again / stays.** Routers decide per query. The OpenClaw server caches the choice only for the same Codex turn (`server.py:1717-1745`).

**Disqualifies.** Server: context window too small (`server.py:197`); none fits gives HTTP 400. Then a configured fallback list on call failure.

**Unsure / missing.** Router error or unknown name: **random model** (`routers.py:425-465`); also fuzzy substring name match.

**Results.** README claims learned routers beat best fixed model by 14.6% relative (paper, not checked).

**Useful.** Context-fit filter before routing (count tools too); ordered failover chain; judge returning task + difficulty, with a safe default; self-check then escalate where checkable; fusion gate's confidence = distance from threshold, plus a high-stakes override.

**Avoid.** Random fallback. Fuzzy name match. Missing price = 0 makes unpriced models "cheapest" (`gate.py:313`). Keyword difficulty. Labels that ignore cost.

**Read.** `meta_router.py`, `route_single` of most routers, custom routers above, server routing. Not read: trainers (mostly), data generation, ComfyUI, benchmark pipeline.

## Three strongest ideas, ranked

1. **Shrunk estimate from a prior (SaveRouter):** if public scores (with a fallback for gaps) serve as the prior, every model has a score on day one and own data takes over smoothly.
2. **Match-a-reference probability, then cheapest passing, else the reference (BEST-Route):** a simple, explainable rule that always ends in a choice (offered as one option, not a pick).
3. **Hard eligibility filters before scoring, with deterministic failover (LLMRouter server):** it gives a clean place for many disqualification reasons, provided the fallback is never random.

Gap across all five: none re-checks the choice during a conversation or protects context by staying. Heimdall must design that itself.
