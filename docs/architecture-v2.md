# Heimdall architecture and build plan, v2

Status: **in build since 2026-12-22.** The founder chose Python/FastAPI now, hosted decision models first, and our own predictor later. Evidence: [full review](reviews/2026-12-22-full-review.md). [system-design.md](history/system-design.md) and [implementation-plan.md](history/implementation-plan.md) describe the earlier TypeScript design and are kept for reference.

## What Heimdall is

Heimdall sends each piece of work to the cheapest model that is good enough, and gives a receipt that proves why. When routing does not beat one good model on a customer's own work, it says so and recommends that model.

The proof is the product. Routing by a decision model is already offered by OpenRouter, Cloudflare and others. Honest per-customer evidence is not.

## Metrics

| Metric                                                               | Target                                                                                                                                         |
| -------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| Cost per verified success, including retries, routing and lost cache | Lower than the best single model                                                                                                               |
| Success rate against the best single model                           | No worse than 2 points lower, by the 95% interval (margin to be confirmed)                                                                     |
| Routing delay added, p95                                             | Under 100 ms for our own code; the hosted decision call is measured separately, has a hard timeout, and runs only when a model is being chosen |
| Spend above a customer's cap                                         | Zero                                                                                                                                           |
| Requests with a complete receipt                                     | 100%                                                                                                                                           |

Every comparison includes four baselines: the best single model, the cheapest model, a task-type table, and the router's own choices shuffled at random.

## Request flow

```mermaid
flowchart TD
  A[Request: Anthropic, Responses or Chat format] --> B[Authenticate, normalise, find session]
  B --> C[Hard rules: capability, context, privacy, health, pins]
  C --> D{Session already has a model and no boundary reached?}
  D -- yes --> H
  D -- no --> E[Features: task type, size, tools, errors, plus answers from a hosted decision model]
  E --> F[Task table and expected cost for each model and effort]
  F --> G[Policy: cheapest that clears the quality floor, else safe default]
  G --> H[Reserve worst-case cost, fail closed]
  H --> I[Call provider, stream live]
  I --> J[Settle cost and write receipt]
  J --> K[Outcome: tests, edits, retries]
  K --> L[Offline learning and release tests]
  L -. new version after passing .-> F
```

## Decisions

1. **A hosted decision model reads the request; our code makes the choice.** The model is called by API, open or closed, behind one swappable interface. It answers a short set of typed questions: task type, difficulty, risk, tool need. A versioned task table maps those answers to the cheapest model and effort that clears the quality floor. It is kept only if removing it makes results measurably worse. **Our own predictor comes later**, when enough outcomes are logged to train and test one. It must then beat this version on work it has not seen.
2. **Models score; code decides.** Prompt text can steer any decision model, so eligibility, risk floors, budgets and pins are ordinary code that a score cannot relax.
3. **Unknown means safe.** A missing baseline, a timeout, an over-long input or low confidence goes to the measured safe default. It never means "all models pass".
4. **One model per session.** Reconsider only at a new task, a new subagent, compaction, an expired cache or a checked failure. Never between a tool call and its result. A switch must repay its cache cost.
5. **Escalation and failover are different.** Failover replaces a broken provider, preferring the same model elsewhere. Escalation answers a failed check: raise effort first, then one stronger model, started from a short handoff rather than the full history.
6. **One ledger.** A request writes one linked record: decision, attempts, usage, cost, outcome. The cap, usage pages, receipts and learning all read it.
7. **Reserve, then settle.** Worst-case cost is held atomically before dispatch. Unknown cost counts as spent. If the ledger cannot be read, the request is refused. No overshoot allowance.
8. **Real streaming.** Events pass through as they arrive. A model change after the first byte is impossible.
9. **A small pool.** Three to five models that are good at different things, chosen from current results. The 2026-12-20 shortlist predates several releases and is to be re-picked.
10. **The extra data transfer is visible.** A hosted decision model means the request text goes to one more company. Send a trimmed request with secrets removed, name the provider in settings and on the receipt, and let a workspace turn it off. When it is off, slow or down, routing falls back to local features and the safe default.

### Which decision model

It must have an API: we have no hardware to run one. Listed on OpenRouter on 2026-12-22, input price per million tokens, output free. None has independent proof of predicting which LLM will succeed, so the choice is made by our own test.

| Model                                           | Price                    | Weights         | Why test it                                                                                                                          | Caution                                                                |
| ----------------------------------------------- | ------------------------ | --------------- | ------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------- |
| Perplexity Decider v1.2 (v1.3 also listed free) | $0.02                    | v1.2 Apache-2.0 | **Proposed starting default.** v1.2 has the best routing-slice result of the API-hosted models we have figures for (84.7, 325 items) | v1.3 has no scores in our research                                     |
| Gemini Decision 2                               | $0.10                    | Closed          | Near the top of one commercial board                                                                                                 | Score came from a secondary source                                     |
| Jev 1.16                                        | $0.021, a 50% discount   | Closed          | Most published routing evidence, for older versions                                                                                  | Contract bars similar or competing products; written permission needed |
| Nemotron 3.5 Decision 8B                        | $0.042, also listed free | Open            | Open and fine-tunable                                                                                                                | Card says confidence is not calibrated                                 |
| Microsoft-Decision-1.1                          | $0.042                   | Closed          | Competitive on one board                                                                                                             | 32K context; score from a secondary source                             |

aiXdecision, Strands and GLiDE are not listed on OpenRouter, so they are out unless a hosted API appears.

Comparing all five on 2,000 public prompts of about 2,000 tokens is about 20 million input tokens, or roughly $1 at these prices. OpenRouter's free versions allow 20 requests a minute and 50 a day across the account without bought credits: enough to prove the connection, not to run the comparison. Check each provider's data terms first, and send only public data until then.

### Receipt

Requested and served model, effort, candidates with predicted success and cost, each exclusion and its reason, session state (new, stayed, switched, locked), whether numbers are estimated or measured with sample size, policy and predictor versions, estimated and actual cost, and cache tokens.

### Log for learning

All of the receipt, plus the probability of choosing each model, features used, provider, idle gap, tool-error counts, outcome type and source, and a missing-outcome flag. No prompt or code content unless a customer opts in.

## Keep, fix, rebuild, delete

"Port" means the logic and its tests carry over if the backend moves to Python. The TypeScript files named below were removed on 2026-12-24; read them at the git tag `old-typescript`.

| Part                                                                                                                | Verdict                                                             |
| ------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- |
| Money arithmetic (`selection/domain/costs.ts`, `invocation/domain/budget.ts`)                                       | KEEP, port with tests                                               |
| Eligibility filters (`selection/domain/eligibility.ts`)                                                             | KEEP, port                                                          |
| Catalog importer, snapshots                                                                                         | KEEP, fix partial failure and refresh                               |
| Contracts package                                                                                                   | KEEP; add tool-call blocks, effort, receipt, certainty              |
| Access keys, sessions, Google sign-in, workspaces                                                                   | FIX: key status, open redirect, login state                         |
| PostgreSQL and its migrations                                                                                       | KEEP the database; new ledger tables by forward migration           |
| Judge adapter interface, continuity logic                                                                           | KEEP the idea, simplify                                             |
| `http/server.ts`, `http/compat.ts`, `coordinator.ts`, `adapters/openrouter.ts`                                      | REBUILD                                                             |
| Routing service and ranking                                                                                         | REBUILD around the flow above                                       |
| Jev questions                                                                                                       | REBUILD: five of eight answers are unused                           |
| Evaluation runner                                                                                                   | REBUILD the task running and scoring; keep the statistics           |
| Python SDK, TypeScript SDK                                                                                          | FIX; the standard OpenAI and Anthropic clients come first           |
| DeepSeek connector                                                                                                  | FIX tool filter and start-up timeout                                |
| Console                                                                                                             | FIX, last: keys, connections, policy, activity with receipts, usage |
| Prepared-route tokens, two-pass tool repair, synthetic task-cost estimator                                          | DELETE                                                              |
| Password login, support desk, demo billing, feature flags, analytics, notifications, operator console, tool library | DELETE or leave behind; none helps choose a model                   |
| Unused `console-client` package, tracked design screenshots, duplicate prompts                                      | DELETE now (cleanup step)                                           |

## Backend language: Python/FastAPI, decided 2026-12-22

The earlier order was to finish the TypeScript build first, then migrate. The review changed the facts behind that order, because the parts to rebuild are the parts that would be migrated.

|                  | Python/FastAPI now (chosen)                                                 | Finish in TypeScript, then migrate      |
| ---------------- | --------------------------------------------------------------------------- | --------------------------------------- |
| Request path     | Written once                                                                | Rebuilt twice                           |
| Future predictor | In the same process as its Python tooling                                   | Separate Python service until migration |
| Existing work    | Ported: money, eligibility, catalog, access. Tests become the specification | Used directly                           |
| Main risk        | Porting access and sessions needs care                                      | Paying for the same rebuild twice       |
| Owner's fluency  | High                                                                        | Lower                                   |

The plan was to keep the TypeScript gateway in place, unused for paid traffic, until the Python one passed the same tests. On 2026-12-24 the founder had the old TypeScript removed instead, except the console and frontend; it is kept at the git tag `old-typescript`. The web console stays TypeScript.

## Build steps

A step is done only when its test passes **through the real server**, using recorded provider data and no injected answer. Steps 1 to 5 need no credits. Step 6 needs roughly $1 for the full decision-model comparison.

| Step | Build                                                                                          | Pass test                                                                                                                                                                     |
| ---- | ---------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1    | Server skeleton, one ledger, reserve and settle, idempotency                                   | 200 concurrent requests against a small cap never exceed it; the same key twice makes one provider call; a database failure refuses the request                               |
| 2    | Provider call, real streaming, cancel, tool calls. Chat and Anthropic formats, then Responses  | First text arrives before the model finishes; cancelling closes the upstream call; a three-step tool conversation replays intact; a dropped upstream does not stop the server |
| 3    | Router v0: hard rules, task-type table, session pinning, model name `auto`, receipts           | Each review routing fault has a failing-then-passing test; every response has a complete receipt; pins never fall back to another model                                       |
| 4    | Access: keys, workspaces, sign-in, limits                                                      | Suspended workspace keys fail; redirect and squatting tests pass; request limits hold                                                                                         |
| 5    | Evaluation lab: offline replay on cleared public data; code tasks run in an isolated container | A known-good answer passes and a known-bad one fails; all four baselines are reported with intervals                                                                          |
| 6    | Hosted decision models compared on the same public prompts, in shadow                          | The best one beats the task-type table alone and shuffled choices on unseen task groups. If none does, the table ships without one                                            |
| 7    | Live check and pilot (needs credits)                                                           | One real request reconciles with the provider's bill; then 100 prompts over the pool                                                                                          |
| 8    | Decide                                                                                         | If one model wins, ship it as the default and keep receipts. If routing wins, turn it on for low-risk work with a permanent single-model holdout                              |
| 9    | Console and savings report                                                                     | A user can add a key, send work, see receipts and see an honest comparison                                                                                                    |

Outside code is pinned to exact versions. LiteLLM is not used as the layer that holds keys: its releases were compromised twice in 2026.

**Step 6 status, 2026-12-22: built, not passed.** The full comparison has not run. A free live check ran on 20 public questions with Perplexity Decider v1.3: 18 of 20 kinds matched our hand sorting, about 0.4 seconds each once warm, $0. That proves the connection, not that it helps. The controls show that this pass test cannot be met with the public data: on hidden subjects, even always recognising the kind of work fails (4.3 points below the best model, at 53% of its cost). On subjects we have evidence for, the same control passes clearly (3.4 points above, at 57%), and random answers fail. So the data can judge "recognises work we know", not "handles work we have never seen". Which of the two decides is the founder's choice. See [the comparison](../apps/api/lab/decisions.md).

**Proposed new design, 2026-12-23:** after reading 43 open-source routers, see [redesign.md](redesign.md). It starts from the vision; the phases are in [build-plan.md](build-plan.md). Not approved or built.

**Proposed change of direction, 2026-12-22:** route by what agents do, such as literature review or SQL, instead of exam subjects, and pick the best value rather than the cheapest listed model. See [agent tasks and the best-value rule](agent-tasks.md). Not approved or built yet.

## What it costs to learn more

At current list prices, one single-turn prompt with 1,000 tokens in and 2,000 out costs about $0.08 across a five-model pool like Opus 5.5, GPT-6.1 Sol, Gemini 3.8 Flash, DeepSeek V4.1 Flash and Haiku 5.5. So 100 prompts cost about $8 and 300 about $23, before reasoning tokens, which can multiply that several times. The USD 25 cap fits a first pilot.

Agentic coding tasks are far dearer: public results range from about $0.14 to $6.83 per task per model. Those wait until the pilot shows a gain worth measuring.

## Hardware

The development PC has two cores, 8 GB of memory and no graphics card. It runs the gateway. Decision models are called by API, so no graphics card is needed.

## Risks

- **Routing may not beat one good model.** Step 8 is a real stopping point, and receipts and spend control are still useful without routing.
- **Public data covers other models.** It can choose the method, not certify our pool.
- **Provider terms** restrict using some models' outputs to build competing products. Train on open-model outputs and our own test results; get advice before selling a trained predictor.
- **The decision model is a dependency.** Prices, terms and versions can change. Pin the version, log it on every receipt, and re-test before switching.
- **Claude Code** is not supported by Anthropic with non-Claude models, so that use may break.
