# Agent tasks, datasets and the best-value rule

Researched 2026-12-22. **A proposal: nothing here is built yet.** It replaces the exam subjects used in step 6 with tasks that agents really do.

Licences and sizes were read from each dataset's own page, unless marked _(search only)_. "Not stated" means ask before using it in a product.

## 1. Task list

The agent can name its task. If it does not, the decision model picks from this list. Anything else goes to the safe default.

| Area | Tasks |
| --- | --- |
| General chat | answer a question; explain or teach; write or edit; summarise; plan or advise; long conversation with memory |
| Academic research | find papers; answer from papers with citations; literature review; read a data table or figure; reproduce or analyse results |
| Web research | find a hard-to-find fact; combine many sources into a report; operate a website; pull structured data from pages |
| Text to SQL | simple query; query on a large real database; ask back when the request is unclear; fix or change a database |
| Coding | write a function; fix a bug in a repository; build a feature; work in a terminal; build a web page or interface; review code |
| Customer care | look up and answer; change an order or booking under rules; guide troubleshooting; know when to refuse or hand over |
| Adjacent: data analysis | multi-step analysis of files; charts and reports |
| Adjacent: office assistant | email, calendar and documents across apps; professional documents |
| Adjacent: tool use | choose and call the right tool, many steps in a row |

## 2. Where scores can come from

### Ready-made scores for several models

These matter most: they fill the scorecard without paying for tests.

| Source | What it has | Limits |
| --- | --- | --- |
| [OpenRouter benchmarks API](https://openrouter.ai/docs/api/api-reference) | 372 current models. Coding agent, finance, legal, health, engineering and strategy indexes; web search; airline customer care and science questions with **cost per task**; web design. Free to read, updated often | Averages, not single tasks. Credit Artificial Analysis when republishing |
| [HM-Router bench](https://github.com/hmarkc/HM-Router) | 1,648 tasks from 12 agent benchmarks, 73 models, 25 agent frameworks, **a result for each task**. 5 MB | Licence not stated. No costs. Older models |
| [Exgentic agent traces](https://huggingface.co/datasets/Exgentic/agent-llm-traces-v2) | 10,056 agent runs on apps, coding, browsing and customer care, with **success, cost, time and tokens** | CDLA-Permissive-2.0. Mostly older models |
| [tau2-bench submissions](https://github.com/sierra-research/tau2-bench) | Customer care: airline, retail, telecom, banking. Many models, and how often each succeeds 1 to 4 times in a row | MIT. Many entries cover banking only |
| [Open Agent Leaderboard](https://huggingface.co/datasets/open-agent-leaderboard/results) | Model and framework pairs on six benchmarks | CDLA-Permissive-2.0. Averages |

### Tasks for testing our own models

| Area | Dataset | Licence |
| --- | --- | --- |
| General chat | [WildBench](https://huggingface.co/datasets/allenai/WildBench): 1,024 real user requests | Apache-2.0 (code repository) |
| | [WildChat-1M](https://huggingface.co/datasets/allenai/WildChat-1M): real conversations | ODC-BY |
| | [Arena human preference 140k](https://huggingface.co/datasets/lmarena-ai/arena-human-preference-140k): which answer people preferred | CC-BY-4.0 |
| | [WritingBench](https://github.com/X-PLUG/WritingBench) | Apache-2.0 |
| | [LongBench v2](https://huggingface.co/datasets/zai-org/LongBench-v2): long documents | Apache-2.0 |
| Academic research | [AstaBench](https://github.com/allenai/asta-bench): over 2,400 problems, including literature review and paper finding | Apache-2.0; access by request |
| | [LitSearch](https://github.com/princeton-nlp/LitSearch): finding papers | MIT |
| | [ScienceAgentBench](https://huggingface.co/datasets/osunlp/ScienceAgentBench) | CC-BY-4.0 |
| Web research | [BrowseComp-Plus](https://huggingface.co/datasets/Tevatron/browsecomp-plus): 830 questions over a fixed set of pages, so results can be repeated | MIT |
| | [DeepSearchQA](https://huggingface.co/datasets/google/deepsearchqa), [FRAMES](https://huggingface.co/datasets/google/frames-benchmark) | Apache-2.0 |
| | [DeepResearch Bench](https://github.com/Ayanami0730/deep_research_bench): long reports | Apache-2.0 |
| | [WebArena](https://github.com/web-arena-x/webarena): operating websites | Apache-2.0 |
| Text to SQL | [LiveSQLBench](https://huggingface.co/datasets/birdsql/livesqlbench-base-lite) | CC-BY-4.0 |
| | [BIRD-Interact](https://huggingface.co/datasets/birdsql/bird-interact-lite): asks back when unclear | CC-BY-SA-4.0 |
| | [Spider 2.0](https://github.com/xlang-ai/Spider2): large real databases | MIT |
| Coding | [SWE-bench Pro](https://github.com/scaleapi/SWE-bench_Pro-os) | MIT |
| | [Terminal-Bench 2](https://github.com/harbor-framework/terminal-bench-2) | Apache-2.0 |
| | [SWE-rebench leaderboard](https://huggingface.co/datasets/nebius/SWE-rebench-leaderboard): fresh tasks | CC-BY-4.0 |
| Customer care | [tau2-bench](https://github.com/sierra-research/tau2-bench) | MIT |
| | [CRMArena-Pro](https://huggingface.co/datasets/Salesforce/CRMArenaPro) | **CC-BY-NC: not for commercial use** |
| Data analysis | [DABstep](https://huggingface.co/datasets/adyen/DABstep): over 450 tasks | CC-BY-4.0 |
| Office assistant | [AppWorld](https://github.com/StonyBrookNLP/appworld) | Apache-2.0 |
| Tool use | [Toolathlon](https://github.com/hkust-nlp/Toolathlon) | MIT |

**Text-to-SQL answers are often wrong.** A January 2026 paper reports errors in 52.8% of BIRD Mini-Dev and 62.8% of Spider 2.0-Snow examples ([source](https://arxiv.org/abs/2601.08778), _search only_). Check any item before scoring with it.

**Weakest coverage:** writing, long conversations and page crawling. No good source of current scores was found for them.

## 3. The best-value rule

**Not decided.** On 2026-12-22 the user set this aside. It is one suggestion to discuss later.

Same request, same scores, same prices: always the same choice.

**Step 1. Remove models that cannot do it.** Pass or fail, never traded for price: context window; image, audio or file support; tools and structured output; data and privacy rules; available now; fast enough for the limit the agent sets.

**Step 2. Take each model's score for this task,** not its overall rank. Lower it when there is little evidence, so a lucky result on 40 tasks does not beat a solid one on 1,000.

**Step 3. Drop the big gaps.** Remove any model too far below the best one for this task. The allowed gap is smaller for risky work.

**Step 4. Pick the lowest expected cost:**

> expected cost = cost of the job + chance of failing x cost of a failure

- **Cost of the job** is measured for each task: all steps, thinking tokens, and re-reading the conversation if we switch model. Price per token misleads, because some models use many more tokens.
- **Cost of a failure** is the one thing only the owner can set. A failed chat reply costs little; a wrong refund costs a lot. A higher value moves the choice towards stronger models. This is what decides between the 9th and the 14th model.

**Step 5. Settle ties the same way every time.** If two scores are too close to tell apart, take the cheaper; then the faster; then the first by name.

**Step 6. Stay on the chosen model** until the task changes.

### Is anything wrong with the first list of criteria?

| Criterion | Verdict |
| --- | --- |
| Cost | Keep, but for the whole job, not for each token |
| Intelligence from benchmark position | Change to the score on this task. Position hides whether the gap is large or tiny |
| Context window, modality | Keep, as pass or fail |
| Latency | Keep as a limit. Past "fast enough", speed should not buy lower quality |
| Missing | Cost of a failure; how sure we are of the score; success several times in a row; switching cost; privacy rules |

### A real example: airline customer care

From OpenRouter's own test, read 2026-12-22.

| Model | Success | Tasks | Cost of a job | Cost of a success |
| --- | --- | --- | --- | --- |
| DeepSeek V4.1 Flash (Sept) | 74.9% | 250 | $0.039 | $0.052 |
| DeepSeek V4.1 Flash (Oct) | 73.3% | 150 | $0.024 | $0.032 |
| Claude Haiku 5.5 | 72.8% | 200 | $0.012 | $0.016 |
| Gemini 3.8 Flash | 71.3% | 47 | $0.210 | $0.295 |

The success rates are too close to tell apart, but Gemini costs 18 times as much as Haiku for a job. The rule picks Haiku. Opus 5.6 and GPT-6.2 Sol have no result on this test, so it cannot say whether paying more would help.

## 4. Warnings

- **Existing routers mostly do not win.** An October 2026 test of 17 settings of commercial routers found that none beat always using one good mid-priced model on both quality and cost ([source](https://huggingface.co/blog/PeterKruger/router-benchmark-2026-10)). A perfect chooser could have gained about 12 points at about 98% less cost than the best model, so the prize is real but nobody tested had reached it. "One good model for everything" stays our baseline.
- **The framework around the model matters.** HM-Router found the best model often changes from one agent framework to another. Scores for Ruby and Alfred must come from Ruby and Alfred.
- **Public tests leak into training.** Prefer fresh or private tasks for the final decision.
- **Our default may be out of date.** Artificial Analysis scores Claude Opus 5.6 above GPT-6.2 Sol on every index where both appear (65 against 54 overall), and OpenRouter lists it cheaper ($4.40 and $22 per million tokens against $6 and $30). Both were tested at maximum effort, which we may not use.

## 5. Plan

1. Agree the task list and what a failure costs for each task.
2. Fill the scorecard from the ready-made scores, each marked with its source, date and sample size. **Started 2026-12-22:** `apps/api/src/heimdall_api/scorecard.json` holds every model OpenRouter lists. Text-to-SQL scores from [AIMultiple](https://aimultiple.com/text-to-SQL) and [LiveSQLBench](https://livesqlbench.ai) are added, and academic-research scores from [AstaBench](https://allenai.org/asta/bench), six 2026 papers and one Google test, all credited in `apps/api/lab/published.json`. The other sources are not.
3. Build the best-value rule and test it on tasks held back from HM-Router and Exgentic, against one good model for everything. No paid calls.
4. Run small tests of the pool on real Ruby and Alfred tasks. This costs money and needs approval first.
5. Update scores from the outcomes that agents report.
