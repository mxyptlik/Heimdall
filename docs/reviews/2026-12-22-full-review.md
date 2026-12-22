# Full review and routing research, 2026-12-22

Read-only review of the whole repository at `8c8ebb9`, plus twelve research reports. The design that follows from it is in [architecture-v2.md](../architecture-v2.md).

**How to read the labels**

- **Checked**: confirmed in the code after the reviewer reported it.
- **Reproduced**: the reviewer ran it locally; not run a second time.
- **Reported**: traced by a reviewer in code; not independently checked.

No paid calls were made and no live provider was used.

## Verdict

The pure parts are sound: exact money arithmetic, hard eligibility filters, catalog snapshots, API key hashing, sessions, tenant scoping in most stores, and the schema package. The request path that customers would use is not. It does not cap spend, does not stream, breaks multi-step tool use, can charge twice, and keeps no record of why a model was chosen. Heimdall should carry no paid traffic until that path is rebuilt.

## Findings that decide the architecture

### Money

| Finding                                                                                        | Evidence                                                                                   | Status                      |
| ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ | --------------------------- |
| The hard cap is not cumulative: request cost is never saved, so committed spend is always zero | `http/server.ts` `recordActivity`; `invocation/adapters/postgres.ts` `committedSpendMinor` | Checked                     |
| The cap is enforced at 1.2 times its value                                                     | `invocation/application/price-bound.ts` `capWithOvershoot`                                 | Checked                     |
| The paid-test budget is not connected to dispatch                                              | `main.ts` uses it only for operator screens                                                | Checked                     |
| If the budget read fails, requests continue                                                    | `http/server.ts`                                                                           | Reproduced                  |
| Two concurrent requests with one idempotency key made two provider calls                       | duplicate claim status ignored in `http/server.ts`                                         | Checked in code, reproduced |
| `max_tokens: 16` was sent as 4,016; the price bound ignores that reserve and tool schemas      | `coordinator.ts`                                                                           | Checked in code, reproduced |
| Cancelling after headers arrive does not stop the provider                                     | `adapters/openrouter.ts` removes the abort listener                                        | Checked in code, reproduced |
| SDKs report `not_started` even when a call may have been billed                                | both SDK clients                                                                           | Checked                     |

### Request path

| Finding                                                                      | Evidence                                                | Status                      |
| ---------------------------------------------------------------------------- | ------------------------------------------------------- | --------------------------- |
| A dropped upstream stream can crash the process                              | unawaited `reader.cancel()` in `adapters/openrouter.ts` | Checked in code, reproduced |
| Streaming is buffered: nothing is sent until the model finishes              | `http/server.ts` SSE branch                             | Reported by three reviewers |
| Tool results lose their call ID; one streamed tool call becomes three        | `adapters/openrouter.ts`                                | Checked in code, reproduced |
| Every invocation is cut off at 30 seconds                                    | `http/server.ts`                                        | Checked                     |
| Completed responses stay in memory without limit                             | `idempotencyMemory` in `http/server.ts`                 | Checked                     |
| OpenAI-compatible endpoints need a fixed `cand_*` model, so they never route | `http/compat.ts`                                        | Checked                     |

### Routing

| Finding                                                                                                 | Evidence                                                                 | Status              |
| ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------ | ------------------- |
| Tools not marked essential are removed; compat and the DeepSeek connector mark every tool non-essential | `routing/application/route.ts`, `http/compat.ts`, connector `routing.ts` | Checked             |
| Beyond about 8,000 tokens the judge is skipped and the risk floor disappears                            | `understanding/adapters/jev.ts`                                          | Reproduced twice    |
| If the baseline model is missing, every model passes the quality floor                                  | `selection/domain/ranking.ts`                                            | Checked, reproduced |
| A flat USD 0.05 switching bar keeps cheap work on expensive models                                      | `routing/application/route.ts`                                           | Checked, reproduced |
| A strict model pin still returns fallbacks                                                              | `routing/application/route.ts`                                           | Reproduced twice    |
| Measured evidence and calibrated thresholds are never wired in                                          | `main.ts`                                                                | Checked             |
| The decision is discarded on real invocations; `decision_metadata` is never written                     | `http/server.ts`                                                         | Checked             |

### Security and trust

| Finding                                                                                      | Status                      |
| -------------------------------------------------------------------------------------------- | --------------------------- |
| A personal email address is the default platform operator                                    | Checked                     |
| Login return check accepts `/\host`, an open redirect                                        | Checked in code, reproduced |
| Registration creates the account before the email is proven, allowing squatting and takeover | Checked                     |
| No request rate limits; the quota function has no caller                                     | Checked                     |
| API keys are not checked against workspace or application status                             | Checked                     |
| Any signed-in user who knows a workspace ID can read its model list                          | Checked                     |
| One-time codes are logged when `HEIMDALL_ENVIRONMENT` is unset                               | Reported                    |
| Callers can name an older, looser policy version                                             | Reported                    |

### Product surface

| Finding                                                                                       | Status     |
| --------------------------------------------------------------------------------------------- | ---------- |
| Adding a provider key in the console calls routes that do not exist                           | Checked    |
| Status page and changelog content was invented                                                | Checked    |
| The Python quickstart's main call fails after the model has been paid for                     | Reproduced |
| The DeepSeek harness timeout is slow start-up (up to 108 of 180 seconds), not a routing fault | Reproduced |
| After the first tool call the connector shows 24 tools instead of the 1 selected              | Reproduced |
| Support tickets, invitations and workspace deletion dead-end                                  | Reported   |

### Claims and tests

Of 58 task cards, about a third are fully true as marked. The rest are partly working, work only with fixtures, or are not wired in. The common cause is a test that injects the missing piece. The evaluation system holds four sample tasks, and its two executable checks look only for the word "fixed".

**Correction to the 2026-12-20 record.** `REAL-ROUTING-20261220-01` in `brain.md` overstated three things: that escalated risk is reliably held to baseline quality, that degraded routing is conservative, and that measured evidence replaces priors in the running gateway. The tests behind it covered short requests with the baseline present and injected the measurements.

## What the research says

Findings marked (F) were checked at the primary source by a separate fact-checking pass. The rest were read by one researcher.

1. **Simple predictors match complex ones.** Across 21 routers on five benchmarks the top five differ by about 0.22 points, and all sit 10.6 to 29.4 points below a perfect choice (F, [2606.07587](https://arxiv.org/abs/2606.07587)).
2. **Routers often lose to one good model.** LLMRouterBench reports at best 4% relative accuracy gain or 31.7% cost saving (F, [2601.07206](https://arxiv.org/abs/2601.07206)). RouteMatrix ran 28 routers on real coding-agent tasks and found they usually solved fewer than the best single model without saving money ([2612.09311](https://arxiv.org/abs/2612.09311)).
3. **Routing can pay in production.** Databricks reports up to 50% lower coding cost in a two-week crossover with about 800 engineers. GitHub Copilot estimates 7 to 20% with a small encoder. Both are vendor results on their own traffic.
4. **A decision model should supply features, not choose the model.** Asking Jev to pick directly scored 3.8 points below a predictor trained on its answers (F, [2609.34736](https://arxiv.org/abs/2609.34736)). Its 0.9-point edge over plain embeddings was not significance-tested and reversed on unseen domains.
5. **No decision model has independent evidence of predicting which LLM will succeed.** High decision-board scores do not imply good routing.
6. **Calibration and policy carry more gain than the classifier.** One tool-calling study gained 4.6 points from calibrated thresholds and almost nothing from changing encoders ([2605.07112](https://arxiv.org/abs/2605.07112)).
7. **Stay on one model within a session.** Copilot traces show cache hits falling to 6% after a model switch ([2608.00101](https://arxiv.org/abs/2608.00101)). Sources disagree on per-turn routing, so switching must be priced, not banned.
8. **Escalate on checked failure, once.** For Claude models, restarting on the strong model beat handing over the cheap model's history: 79.2% at $0.90 against 69.2% at $1.61 ([2608.24358](https://arxiv.org/abs/2608.24358)). Two-turn early judgement helped one model pair and hurt another (F), so it is not an early feature.
9. **Every decision model tested can be steered by text in the prompt** (F, [2611.03759](https://arxiv.org/abs/2611.03759)). Budgets and safety rules must live in ordinary code.

### Decision-model candidates

Boards differ and must not be merged. None of these results measures our job. **Founder direction after this review:** closed models are acceptable and the model must be available by API, so the working shortlist is now in [architecture-v2.md](../architecture-v2.md#which-decision-model).

| Model                                              | Terms              | Why it is a candidate                                       | Caution                                                                |
| -------------------------------------------------- | ------------------ | ----------------------------------------------------------- | ---------------------------------------------------------------------- |
| Own predictor on bge-small or Qwen3-Embedding-0.6B | MIT / Apache-2.0   | Learns from our own outcomes; may run on a CPU              | Needs labelled outcomes                                                |
| aiXdecision-4B                                     | Apache-2.0 weights | Vendor-run routing test: 92.07% against 79.88% for Jev 1.14 | 164 questions; distilled from a non-commercial model                   |
| Sage-Decision-1.5-4B                               | Apache-2.0         | Published calibration error 1.21%                           | One week old, vendor-measured                                          |
| Strands Decider v2 E4B                             | Apache-2.0         | Tested on two boards; calibration error about 2 points      | Modest routing slice, 73.1 on 167 items                                |
| Nemotron 3.5 Decision 8B                           | OpenMDW 1.1        | Hosted cheaply; fine-tunable                                | Its card says confidence is not calibrated                             |
| Jev 1.16                                           | Closed             | Reference point                                             | Contract bars similar or competing products; written permission needed |

vLLM-SR d3-mini, the first round's cold-start pick, scores below the 4B models above on the shared private board and has no routing evidence.

### Free data

| Dataset         | Licence found                                                                                  | Use                                        |
| --------------- | ---------------------------------------------------------------------------------------------- | ------------------------------------------ |
| TwinRouterBench | Apache-2.0                                                                                     | Yes; upstream sources keep their own terms |
| EmbedLLM        | Apache-2.0                                                                                     | Yes; card lists no upstream breakdown      |
| LLMRouterBench  | One pass read an MIT file covering the data, added 2026-11-02; another found no stated licence | Re-read the licence file before use        |
| RouterBench     | None for the data                                                                              | No                                         |

## Not covered

Live provider behaviour, load testing, dependency advisories, a browser accessibility check, and whether CI has ever run. OpenRouter may return dated model names that the adapter rejects; the first live call must check this.
