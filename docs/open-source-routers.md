# The world of model routing

Read on 2026-12-23: 43 open-source routers, gateways and router research projects. The decision code of each was read, from the request to the final choice, by eight independent readers who did not see each other's conclusions; the main claims were then checked against the code. The largest projects were read along that path, not in full. Misceo publishes documents only. The readers' full reports, with the exact files read, are in [router-readings](router-readings/). No code was run or copied into this repository. **All results below are the projects' own unless marked otherwise; none was reproduced.**

The Heimdall design that follows from this is in [redesign.md](redesign.md).

## Seven ways to route

| Way | How it decides | Best at | Weak at |
|---|---|---|---|
| Rules and gateways | A person writes the rules: this name goes there, cheapest first | Reliability, control, budgets | Knows nothing about the work |
| Difficulty tiers | Rates the prompt easy to hard and sends hard work to a strong model | Cutting cost quickly | Ignores that models are good at different things |
| Published scores | Filters and ranks models by benchmark | Any model, no training, explainable | One overall score hides task strengths |
| Similar past work | Finds similar earlier prompts and uses what worked | Finding real specialists | Needs results for every model on every prompt |
| Trained predictor | Learns the chance that a given model succeeds on a given prompt | Precision | Data hungry; often tied to a fixed set of models |
| Check and step up | Tries a model, checks the result, retries on a stronger one if it failed | The largest measured gains | Needs a trustworthy check |
| Agent-step routing | Watches a running agent for failures, new messages and lost cache | Long agent sessions | Can waste money by switching |

## What the evidence says

1. **One strong model is hard to beat.** In RouterEval, the best simple router only tied the best single model on average (0.99 to 1.01 times its score, our averages of the paper's rounded tables). NVIDIA's routers about matched the strong model or fell short of it, while costing less.
2. **Routing pays where models differ by task.** TinyRouter beat every single model across two kinds of work (0.858 against 0.835) but gained nothing within maths, where all three models were similar. Avengers-Pro, which groups similar work, reported 7% better accuracy than its best single model.
3. **Checking and retrying gives the most.** PandaOrchestrator, 150 tasks: one pick 77 to 82 solved per 100; up to two attempts, 89 to 91; the best single model, 79. But the AI judge that spotted failures also gave the final marks, and the tasks were single questions without tools, so real gains are probably smaller.
4. **Look again during a conversation.** Switchcraft: routing every turn 73.6% right, only the first turn 67.9%.
5. **But switching costs money.** claude-router, one 60-turn workload: $12.75 with moves to Opus, $4.95 without, same tasks passed. In its 45-test run, routing cost $15.87 and passed 44, Sonnet alone cost $5.75 and passed 42; about $7.64 was switching.
6. **A big pool does not help by itself.** In RouterEval, real routers barely gained as the pool grew from 3 to 1,000, and nearest-neighbour routers got much worse. Its authors call 3 to 10 models most cost-effective.
7. **The agent's own software matters.** HM-Router reached 74% of perfect choice by choosing model and agent software together, against 67% for grouping similar work.
8. **Difficulty is hard to guess.** Intelligent-Model-Router tested its difficulty score on 1,706 questions: it matched real failures only weakly (0.115, prompt length 0.070), and its authors marked it a fail. Wayfinder's score from the shape of the text did slightly worse than random (-0.04).
9. **Logging choices is not learning.** llm-router found that none of 1,608 logged choices had ever been graded.

RouterArena is a public leaderboard for single questions, not agents. Its top router got 82.5% right at $0.67 per 1,000 questions; GPT-5 alone got 74.0% at $10.02. Routers there use different and often newer models, so rank also reflects the pool. RouteLLM, the best-known name, is 50th with 47.0%.

## The ten most useful ideas

| Idea | From | Changed for Heimdall |
|---|---|---|
| Rank models per kind of work | Avengers-Pro | Missing scores stay unknown, not zero |
| Start from an estimate; let real results take over | SAVERouter | Public scores are the starting estimate |
| Trust thin evidence less, but still rank it | PandaOrchestrator | New models can still earn the top place |
| Keep only models close to the best, then choose on value | ClawRouter | Tested scores instead of a hand-written table |
| Named reasons for every rejection, in three strengths | Wayfinder, Routerly | Preferences step aside so there is always a choice |
| Tell a person from the agent's own text | Plano, AutoMode, claude-router | Works for any agent, not only coding |
| Choosing and moving are separate; a move must pay | claude-router, vLLM Semantic Router | Counts the whole cost of finishing the task |
| "Stuck" means the same error after a real fix attempt | claude-router, AutoMode | Extended to non-coding tools |
| Next try goes to a model that fails differently | PandaOrchestrator | Different family until we have our own results |
| Worked, redone or unknown; rest a failing model, then retry | llm-router | Kept per model and task |

## What none of them does fully

No project read here combines task-specific ranking, staying on one model, looking again at the right moments, sound handling of missing data and always choosing. The agent routers handle sessions well but mostly choose between two to five fixed tiers. The task-aware ones mostly treat every request as new. That gap is where Heimdall fits.

## Mistakes to avoid

- **Unknown treated as good or bad.** Avengers-Pro counts a missing score as a failure and a missing cost as zero. LLMRouter's fusion gate treats an unpriced model as free. Routerly gives the best mark when it has no data.
- **Dropping unscored models:** Tokedex, and OrcaRouter Lite's balanced mode.
- **A random model when the router fails:** LLMRouter.
- **Privacy that fails open:** PRISM treats a broken privacy check as "nothing sensitive".
- **Never coming back down:** Switchyard's step-up stays for good by default.
- **A penalty that cannot expire:** llm-router can skip a model that then never gets new results.
- **Scores that depend on who else is in the pool,** so adding one model changes the winner: OrcaRouter Lite, ClawRouter.

## Project by project

"Take" is an idea to rebuild ourselves, not code to copy.

### Trained and research routers

| Project | How it works | Take |
|---|---|---|
| RouteLLM | Learns from human votes whether a prompt needs the strong or weak model of a pair | A bar tuned on real traffic. Only two models; no updates since 2024 |
| Avengers-Pro | Groups similar prompts, ranks models inside each group, one dial from cheap to best | **Rank per kind of work.** Blend nearby groups when unsure |
| MTRouter | Scores the conversation so far together with each model, every turn | The history belongs in the decision |
| Router-R1 | A model trained by trial and error to consult others over several rounds | Not now: needs training hardware |
| TinyRouter | A tiny trained part picks a model and a role | Measure whether there is anything to gain before building |
| HM-Router | Picks model and agent software together | Record which agent sent the request |
| RouteFM | Describes an unknown model from a few observed results; its choice ignores cost | Later: a small fixed set of probes may be enough to place a new model |
| SAVERouter | Blends a starting estimate with real results; chooses which few tests are worth paying for; used 33 to 41% of the data | **The blend: every model has a score from day one.** Later: spend our test budget this way |
| BEST-Route / Hybrid LLM | Takes the cheapest model expected to match the large one, else the large one | One option for best value |
| PRISM | Routes by privacy risk: local, cloud, or cloud with details hidden | Privacy as a gate, but it must fail closed |
| LLMRouter | A library of over 16 methods | A reference for later comparisons |
| xrouter-llm | Chance of success = model strength against prompt difficulty; new models enter by published scores | **Separate the two. A new model needs no retraining** |
| PandaOrchestrator | Small local reader, model cards, cautious estimates, then an ordered list to try | **The closest to our vision: cautious scores, newer version replaces older, retry ladder** |
| aurelio semantic-router | Matches the request to described routes; can ask a decision model | Fast check first, decision model only when unsure |

### Agent and coding routers

| Project | How it works | Take |
|---|---|---|
| NVIDIA Switchyard | Starts cheap, moves up on tool errors, refuses switches that lose too much cache | **When to look again, and failure signals** |
| Plano | Decides on each user message; a session has a switching budget; reads signals from the conversation | **Telling a real person's message from text the agent added** |
| claude-router | Difficulty and activity, then hard limits, target, then a separate decision to move | **Choosing the best model and deciding to move are two steps** |
| Intelligent-Model-Router | 24 kinds of work; follow-ups keep the task; down only when it pays | **"Continue" is not a new task** |
| AutoMode | Learns per project; tries a cheaper start on a few cases and backs out if it fails | Small, reversible trials |
| UncommonRoute | Three signals vote at each step; claims 53% lower cost at equal success on its own team's benchmark | Users can mark a choice too weak or too strong |
| Misceo | Checks the finished answer before serving; steps up if broken. Documents only, code closed | **One model owns a tool loop until it ends**; free checks before paid ones |
| NadirClaw | Rates each request and only moves up. Its "check, then step up" code is not connected to its live server, and its headline used the right answers as help, which it says openly | Free checks; skip a checker where it is known to be weak, such as code |
| pi-model-router | Per turn, planning against doing, session budget | Planning and doing can need different models |
| WayfinderRouter | Fixed rules, no model call; 13 named reasons to reject a model; can step down after calm turns | **Named rejections, applied to backups too** |
| jev-router | One decision-model call per user message picks a tier | Shows the simplest working form |
| open-world model-router | Five fixed tiers; two tool errors in a row move it up | Moving up in the middle of a task |
| kalibr | Its choosing logic runs on its own servers and is not in the public code | **Ask the agent whether it worked**; sort failures by cause |
| WilmerAI | Whole workflows of models, not one pick | Asks whether the topic changed. A backup must not go somewhere less trusted |
| llm-router (ypollak2) | Reorders a list of models by scores and failures; watches for redone work | **Worked, redone, unknown; rest a failing kind of work and retry it later** |

### Gateways

| Project | How it works | Take |
|---|---|---|
| Tokedex | Conditions such as "at least 40 on the Intelligence Index, then cheapest"; shows why others were left out | **Published scores as rules. It uses one overall score; ours is per task** |
| vLLM Semantic Router | Many signals, limits, then several selection methods; guards against bouncing | **A model with missing facts is not assumed capable** |
| LiteLLM | Many strategies: tiers, stuck-agent detection, learning from outcomes | Spotting repeated tool calls. Not as a dependency: see architecture-v2 |
| Routerly | Several policies score every model; a policy that cannot separate them does not count. By its own test, lower quality for modest savings | **Reject, step aside or move back: three strengths** |
| ClawRouter | Scores 15 features of a prompt, then keeps models close to the best for the task. Seen only as compiled code | **Close to the best, then value.** Move failing models back, do not remove them |
| SmarterRouter | Tests local models itself and mixes in public benchmarks | Our own tests should replace public ones over time |
| Claude Code Router, OrcaRouter Lite, ccproxy | Connect agents to any provider; budgets, retries | Easy connection for each agent |
| NVIDIA LLM Router blueprint | Retired in favour of Switchyard | Nothing |

### Benchmarks for routers

| Project | What it tests | Take |
|---|---|---|
| RouterEval | 8,500+ models, 12 tests, no cost or agents | Always compare with best single, random and perfect |
| RouterBench | Quality against cost | The standard cost chart |
| RouterArena | Single questions; accuracy, cost, stability | Charge the router for its own calls; charge unknown prices at the highest |
| TwinRouterBench | Agent steps, real coding tasks, cost including saved context | **The nearest public test of what we do.** Its penalty for unsolved work is too low |

## When they route again

| Project | Rule |
|---|---|
| [NVIDIA Switchyard](https://github.com/NVIDIA-NeMo/Switchyard) | Three settings: every request, every new user message, or once per session. Can stop a switch whose lost cache costs too much. Reads tool errors to spot a struggling model |
| [Plano](https://github.com/katanemo/plano) | Decides again on each user message; reuses the last choice inside a tool loop. Ignores text that the agent injected as if it were the user |
| [Intelligent-Model-Router](https://github.com/sherwinvishesh/Intelligent-Model-Router) | "Continue" keeps the model. Moves up at once; moves down only when it saves money after the lost cache |
| [claude-router](https://github.com/alexei-led/claude-router) | The more a switch costs, the more evidence it needs. Can move up after failures |
| [vLLM Semantic Router](https://github.com/vllm-project/semantic-router) | A switch needs repeated evidence, with a cool-down and a limit on switches so it does not bounce |
| [WayfinderRouter](https://github.com/asdecided/WayfinderRouter) | Optional: once a chat turns hard it stays on the strong model, stepping down after several easy turns |

## What was measured

- [Switchcraft](https://arxiv.org/abs/2605.07112), a tool-calling replay: routing only the first turn got 67.9% of answers right, against 73.6% when routing every turn. It cost 19% less.
- [AutoMode](https://github.com/mralexivy/AutoMode), one task repeated three times: a naive switch from Opus to Sonnet cost $1.83, against $1.66 for staying.
- claude-router, one 60-turn workload: moving to Opus for hard turns cost $12.75 against $4.95, and passed the same 11 of 12 steps.

The last two are single small tests by the projects' own authors. Together they say: look again on every user turn, but switch only for a good reason.

## Checks that rule a model out

Seen in these projects: input types, tools, structured output, reasoning, context with a safety margin, output limit, caller's allowed models and providers, local only, replaced by a newer version, unhealthy, rate-limited, over budget. vLLM's router also rejects a model whose needed facts are missing.

## The exact versions read

The copies are in a temporary folder. To get one back, clone the project and check out this commit.

| Project | Commit | Licence file |
|---|---|---|
| [ArtificialAnalysis/Tokedex](https://github.com/ArtificialAnalysis/Tokedex) | `4532d43cc52e` | MIT License |
| [BerriAI/litellm](https://github.com/BerriAI/litellm) | `046dd5282f6f` | MIT license |
| [BlockRunAI/ClawRouter](https://github.com/BlockRunAI/ClawRouter) | `0485b89d1742` | MIT License |
| [CommonstackAI/TwinRouterBench](https://github.com/CommonstackAI/TwinRouterBench) | `8f27f0279c52` | Apache License |
| [CommonstackAI/UncommonRoute](https://github.com/CommonstackAI/UncommonRoute) | `fdf7304834b5` | MIT License |
| [Continuum-AI-Corp/OrcaRouter-Lite](https://github.com/Continuum-AI-Corp/OrcaRouter-Lite) | `7fd7b05a52cc` | MIT License |
| [Inebrio/Routerly](https://github.com/Inebrio/Routerly) | `e4981c20d904` | AFFERO GENERAL PUBLIC |
| [Junfei-Z/PRISM](https://github.com/Junfei-Z/PRISM) | `49df4f9ad641` | MIT License |
| [LAMDA-Model-Reuse/RouteFM](https://github.com/LAMDA-Model-Reuse/RouteFM) | `b5622a07628a` | Apache License |
| [LAMDA-Model-Reuse/SaveRouter](https://github.com/LAMDA-Model-Reuse/SaveRouter) | `250b7ef35a74` | MIT License |
| [MaySudo/Misceo](https://github.com/MaySudo/Misceo) | `ed84cecae6c3` | Functional Source |
| [MilkThink-Lab/RouterEval](https://github.com/MilkThink-Lab/RouterEval) | `bf94b49cc9f8` | not checked |
| [NVIDIA-AI-Blueprints/llm-router](https://github.com/NVIDIA-AI-Blueprints/llm-router) | `07b0fb689a75` | Apache License |
| [NVIDIA-NeMo/Switchyard](https://github.com/NVIDIA-NeMo/Switchyard) | `718e0ef1efcc` | Apache License |
| [NadirRouter/NadirClaw](https://github.com/NadirRouter/NadirClaw) | `600177319d02` | other |
| [RouteWorks/RouterArena](https://github.com/RouteWorks/RouterArena) | `6a4a5403138e` | Apache License |
| [SomeOddCodeGuy/WilmerAI](https://github.com/SomeOddCodeGuy/WilmerAI) | `63faf545ac48` | GNU GENERAL PUBLIC |
| [ZhangYiqun018/AvengersPro](https://github.com/ZhangYiqun018/AvengersPro) | `dfb60b156c4b` | none |
| [ZhangYiqun018/MTRouter](https://github.com/ZhangYiqun018/MTRouter) | `ee9e4573a128` | MIT License |
| [aicodeking/PandaOrchestrator](https://github.com/aicodeking/PandaOrchestrator) | `83e408c794ef` | MIT License |
| [alexei-led/claude-router](https://github.com/alexei-led/claude-router) | `549e6a6fc47c` | MIT License |
| [asdecided/WayfinderRouter](https://github.com/asdecided/WayfinderRouter) | `5d551341e0f9` | Apache License |
| [aurelio-labs/semantic-router](https://github.com/aurelio-labs/semantic-router) | `ec0bc63c5e29` | MIT License |
| [gargpratyush/jev-router](https://github.com/gargpratyush/jev-router) | `38da6b84ea01` | MIT License |
| [harrrshall/tinyrouter](https://github.com/harrrshall/tinyrouter) | `9b69e0bfd021` | none |
| [hmarkc/HM-Router](https://github.com/hmarkc/HM-Router) | `fb3c0f7cd73f` | none |
| [kalibr-ai/kalibr-sdk-python](https://github.com/kalibr-ai/kalibr-sdk-python) | `ec1bbb432623` | Apache License |
| [katanemo/plano](https://github.com/katanemo/plano) | `b865d61fe742` | Apache License |
| [lm-sys/RouteLLM](https://github.com/lm-sys/RouteLLM) | `0b64fdafe049` | Apache License |
| [microsoft/best-route-llm](https://github.com/microsoft/best-route-llm) | `b13c5bdaaf9a` | MIT License |
| [mralexivy/AutoMode](https://github.com/mralexivy/AutoMode) | `a436c8e30e29` | MIT License |
| [musistudio/claude-code-router](https://github.com/musistudio/claude-code-router) | `6b6ca0cbc473` | MIT License |
| [open-world-project/model-router](https://github.com/open-world-project/model-router) | `2cb8fc85e8c0` | MIT License |
| [peva3/SmarterRouter](https://github.com/peva3/SmarterRouter) | `3e705e324494` | MIT License |
| [sherwinvishesh/Intelligent-Model-Router](https://github.com/sherwinvishesh/Intelligent-Model-Router) | `116132359b9d` | Apache License |
| [starbaser/ccproxy](https://github.com/starbaser/ccproxy) | `f2c47695b083` | Affero General Public |
| [ulab-uiuc/LLMRouter](https://github.com/ulab-uiuc/LLMRouter) | `f026119a1837` | MIT License |
| [ulab-uiuc/Router-R1](https://github.com/ulab-uiuc/Router-R1) | `801a240e3770` | Apache License |
| [vllm-project/semantic-router](https://github.com/vllm-project/semantic-router) | `bff206da6fd6` | Apache License |
| [withmartian/routerbench](https://github.com/withmartian/routerbench) | `cc67d1008bd8` | MIT License |
| [xorbitsai/xrouter-llm](https://github.com/xorbitsai/xrouter-llm) | `b4ab048178d8` | other |
| [yeliu84/pi-model-router](https://github.com/yeliu84/pi-model-router) | `c03b04e6dec6` | MIT License |
| [ypollak2/llm-router](https://github.com/ypollak2/llm-router) | `d4f7b0944a20` | MIT License |
