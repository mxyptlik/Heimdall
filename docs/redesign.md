# Heimdall: the design

**Status, 2026-12-23: proposed. Not approved, not built, not measured.** It starts from the product vision, not from the current code. The ideas come from reading the decision code of 43 open-source projects (one, Misceo, publishes documents only): see [the world of model routing](open-source-routers.md).

## What it is

Heimdall gives every piece of an agent's work to the model that fits that work best, keeps it there while the work continues, notices when it is going wrong, and learns from how it ended.

## Six promises

1. **Fit the task, not the domain.** "Write SQL" is a task. "Finance" is not.
2. **Same task, same model.** Context is worth money and quality.
3. **Always look again at the right moments.** Never once per chat, never on every tool step.
4. **Always choose.** Missing data lowers trust in a model. It never stops the decision.
5. **Say why.** Every choice, rejection and move has a recorded reason.
6. **Work for any agent.** Change the address and the key, and it works. Heimdall never needs to know which agent is calling, and nothing depends on the agent helping.

## Any agent, through open standards

We cannot know who will connect. So every feature must work with nothing but an ordinary request, and get better if the agent offers more.

| Level                  | What the agent does                                                                  | What Heimdall gets                                     |
| ---------------------- | ------------------------------------------------------------------------------------ | ------------------------------------------------------ |
| **0. Nothing special** | Changes the address and key, asks for model `auto`                                   | Everything below works, from the request alone         |
| **1. Standard extras** | Sends fields its own tools may already send: a session id, a trace id, an agent name | Surer about which conversation and agent this is       |
| **2. Reports results** | Sends a standard evaluation event, or one small call                                 | Knows, instead of guessing, whether the work succeeded |

| Need                                  | Standard used                                                                                                                                            | State of the standard                                                                              |
| ------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Send requests                         | OpenAI Chat Completions, Anthropic Messages, and Responses through [Open Responses](https://openresponses.org/specification)                             | The first two are vendor formats everyone copies; Open Responses is a published open specification |
| Follow one piece of work across calls | [W3C Trace Context](https://www.w3.org/TR/trace-context/), `traceparent`                                                                                 | Final W3C standard                                                                                 |
| Name the conversation                 | The formats' own fields first; then `gen_ai.conversation.id` in [W3C Baggage](https://www.w3.org/TR/baggage/), which is our own pairing of two standards | Baggage is a candidate standard                                                                    |
| Report how it went                    | [OpenTelemetry's evaluation event](https://github.com/open-telemetry/semantic-conventions-genai), linked by response id                                  | Still marked as in development, so it sits behind a thin layer we can change                       |
| Describe our own service              | OpenAPI                                                                                                                                                  | Final                                                                                              |

Rules that follow:

- Anything specific to Heimdall is an optional header. Request and reply bodies stay standard.
- No rule may name an agent, for example "if this is Claude Code". Recognising text that agents add is a list of patterns kept as data, and Heimdall still works when no pattern matches.
- A field Heimdall does not know is passed on or ignored with a note, not refused, unless it could break the spending limit.
- Tasks describe kinds of work, never products or agents.

### Learning without being told

Agents send the whole conversation each time. So **the next request shows how the last answer went**: a tool failed, the same error came back, the person corrected it, or the work moved on. Heimdall reads that at no cost and with no help.

It has a limit. It shows trouble well and success poorly. "Moved on" is recorded as _no trouble seen_, never as success. Learning from observed signs is therefore slower and more cautious than learning from reports.

## How it works

```mermaid
flowchart TD
  A[Agent sends a request] --> B{1. Is this a moment to decide?}
  B -- "no: the agent is mid-step" --> R[7. Run on the current model]
  B -- "yes: new message, stuck, model down, chat shortened" --> C[2. Read the task]
  C --> D[3. Remove models that cannot or may not do it]
  D --> E[4. Rank the rest for this task and drop the weak tail]
  E --> F[5. Pick the best value]
  F --> G{6. Is moving worth it?}
  G -- no --> R
  G -- yes --> M[Move, with a short note on why] --> R
  R --> O[8. Did it work?]
  O -- "stuck" --> C
  O --> L[(Results, with where each came from)]
  L -. "9. learn" .-> E
```

### 1. The moment

A decision is made only when something real happened:

- a person sent a new message;
- the agent is stuck (part 8);
- the current model is down, or can no longer do what is needed, for example an image arrived;
- the chat was shortened or its saved context expired, so moving is cheap.

A tool result, or text the agent's software added by itself, is not a person speaking. Heimdall works this out from the shape of the message. Between a tool call and its result, the model never changes.

_From Plano, AutoMode, claude-router and Misceo._

### 2. The task reader

It answers four questions: **which task, same task or new, what does it need** (tools, images, length, format), and **how sure**.

1. A fast, cheap check of the request against described tasks. The system prompt and the list of tools say a lot about the work.
2. Only if that is unsure, ask a hosted decision model, with a strict time limit.
3. If the agent happens to name its task, that wins.

"Continue" and "that didn't work" belong to the same task. If the reader is torn between two tasks, both rankings are blended by how likely each is. If the reader fails, the current task stands; for a first message, the general ranking is used. When unsure, Heimdall may stay or go up, never down.

**Difficulty is only a weak hint.** Two projects tested their own difficulty score honestly: one barely beat prompt length and the other did slightly worse than random.

_From aurelio semantic-router, Avengers-Pro, jev-router and Intelligent-Model-Router._

### 3. The gates

Three strengths, each with a named reason. Backup models pass the same gates.

| Strength       | Reasons                                                                                                                                                                                                                                                                                                                                  | Can it be relaxed?            |
| -------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------- |
| **Never**      | Privacy or region not allowed; not on the customer's list; over the spending limit; cannot read the input type; known to lack tools, required format or streaming; context or output limit too small with a safety margin, counting the reply; retired; no working account; no known price, because the spending limit could not be kept | No                            |
| **Not now**    | Provider down; rate-limited; too many recent errors; too slow for the limit; failing at this task in our own results                                                                                                                                                                                                                     | Yes, soonest to recover first |
| **Rather not** | Needed fact is unknown; replaced by a newer version; preview release; no evidence near this task                                                                                                                                                                                                                                         | Yes, moves to the back        |

Unknown never counts as good. A model with an unknown needed ability is used only when no model known to have it is left. An unknown price is never treated as free. If a safety check itself breaks, the answer is "not allowed".

**When nothing is left:** relax "rather not", then "not now". "Never" is not relaxed. If the customer's own rules forbid every model, no router can choose honestly, so Heimdall says exactly which rule to change. That is the only case without a choice.

_From Wayfinder, Routerly, PandaOrchestrator and vLLM Semantic Router._

### 4. The ranking

A candidate is a **model and its thinking effort**, because the same model scores differently at each effort.

Every task has a full ranking, worked out ahead of time. Each candidate's estimate uses the best evidence available, in this order:

1. our own results on this task;
2. public tests of this task;
3. public tests of related tasks;
4. overall strength and the model's family.

These are blended, not switched: with few results of our own the public estimate leads; as results arrive, they take over. The thinner the evidence, the lower the cautious score used for choosing. Public scores are never compared across tests directly. Each test is first tied to one common scale by the models it shares with the others, because last among the strongest can beat first among the weakest.

Then the weak tail is dropped: only models close to the best for this task go through. How close is a setting.

**Tested on our scorecard** (`python -m lab check-ranking`). We hid 2,345 real results, a tenth at a time, and ranked without them:

| Ranked by                                | Pairs in the right order | Among the strongest models |
| ---------------------------------------- | ------------------------ | -------------------------- |
| Overall strength only                    | 86.0%                    | 70.0%                      |
| Plus tests of the same and related tasks | 86.2%                    | 71.0%                      |

So **an estimate is good enough to drop weak models and not good enough to separate the best ones**, and so far **knowing the task adds almost nothing to knowing which models are strong overall.** Close calls need a real test or our own results. This says nothing yet about live agent work.

_Correction, 2026-12-23: this section first said 4,057 scores and 88%, and the task blend looked clearly useful. 109 batch and free listings carried copies of another model's scores, which leaked the answers. With the copies removed the same method shows no clear gain from the blend: 0.001, range -0.040 to 0.042._

_From SAVERouter (blending), PandaOrchestrator (caution), Tokedex (effort) and ClawRouter (closeness)._

### 5. Best value

**Decided by the owner, 2026-12-24.** Three of the rules below became one, with no predictions:

1. Drop models below a pass mark. If none reaches it, take the strongest allowed.
2. Keep the ones close to the best. The setting says how close: best, balanced (the default) or save.
3. Take the cheapest.

Customers can also choose which models Heimdall may use, and which it must never use. Models only, not whole companies (owner decision, 2026-12-24). They can also refuse hosts that store prompts or train on them; that is their choice and is off by default (owner decision, 2026-12-24). "Count the price of failing" was turned down because it predicts, and "match a trusted model" is left for later. The rules that were considered:

| Rule                       | In plain words                                                        | Used by                                    |
| -------------------------- | --------------------------------------------------------------------- | ------------------------------------------ |
| Close, then cheapest       | Among models within a set distance of the best, take the cheapest     | ClawRouter's cut-off, vLLM Semantic Router |
| Good enough, then cheapest | Cheapest model above a fixed bar; if none, the best                   | xrouter-llm, NVIDIA blueprint              |
| Dial                       | One slider between quality and cost                                   | Avengers-Pro, RouterBench                  |
| Count the price of failing | Cost of this try, plus the chance it fails times the cost of the next | PandaOrchestrator                          |
| Match a trusted model      | Cheapest expected to match a named strong model; if none, that model  | BEST-Route                                 |

Under every rule, cost should mean the expected cost of finishing the task, not the price per token. A wordy cheap model can cost more.

### 6. The move check

Picking the best model and moving to it are two decisions. On a first message there is nothing to lose, so take the pick. Otherwise:

- **Same task, working well:** move only if the gain is clear and the saving over the steps likely to remain is more than the cost of rebuilding the context, including the likely cost of coming back.
- **Stuck, or the model cannot do it:** move without needing a saving, inside the spending limit.
- **New task:** choose freshly. The current model's saved context counts as a discount, not a veto.
- **Up quickly, down slowly:** coming down needs several calm steps or a natural break.

The new model gets a short note: what the task is, and what already failed.

_From claude-router, Intelligent-Model-Router, vLLM Semantic Router, Wayfinder and Switchyard._

### 7. The run

One model owns a tool loop until it ends. If a provider fails before the first word reaches the user, the next model on the list takes over. After the first word it cannot, because the answer is already on screen. A backup never sends data somewhere less trusted.

_From Misceo and WilmerAI._

### 8. Did it work?

Cheapest signs first:

1. **Free checks:** empty answer, cut off, broken format, invalid tool call, repeating itself.
2. **Stuck:** the same error returns after a real attempt to fix it. A dead service, missing file or flaky test is not the model's fault.
3. **The person:** they redo, reject or correct the work.
4. **A report,** if the agent or its test system sends one. The best signal, and always optional.
5. **An AI judge,** on a sample, and only for tasks where it proved reliable.

Signs 1 to 3 come from the traffic itself, so they work for every agent. The result is **worked, redone, no trouble seen or unknown**, with where it came from. The last two never count as success.

**When stuck:** with weak evidence, let the same model think harder. With strong evidence, move to the next model, preferring one that tends to succeed where this one fails. Until we have results to know that, choose one from a different family.

_From claude-router, AutoMode, llm-router and PandaOrchestrator._

### 9. Learning

- Every decision logs what was considered, why others were rejected, the choice, its chance of being chosen, the agent, the cost and the result.
- Results update the ranking for that model on that task.
- A model that keeps failing at one task is moved to the back for that task, then tried again later. It is never deleted.
- New models enter through their public scores and family, then earn a place in small trials the customer has switched on. No trials in the middle of a task.
- Later, with enough results, these logs can train Heimdall's own predictor.

_From llm-router, ClawRouter, SAVERouter and MTRouter._

## An example

A support agent is asked to refund an order. The task is "customer care with actions", which needs tools. Models without tools go, and so does any the customer does not allow. The rest are ranked on customer care tests; those far behind the best are dropped, and the value rule picks one. Twelve tool calls follow on that model with no new decision. The customer writes "it still says pending": same task, so it stays. The refund tool then rejects the same malformed request again after a correction, so Heimdall calls it stuck and hands over to a model from another family with a note. The refund goes through, and the customer says thanks and asks something else: no trouble seen. The failure and the recovery both count towards the next ranking. The support agent's makers wrote no code for any of this.

## What was left out on purpose

| Seen elsewhere                                                         | Why not                                                             |
| ---------------------------------------------------------------------- | ------------------------------------------------------------------- |
| Easy, medium and hard tiers as the main idea                           | Ignores what each model is good at, and difficulty is hard to guess |
| Random model when the router fails (LLMRouter)                         | Fall back to the current or general best                            |
| Missing score as zero, missing price as free (Avengers-Pro and others) | Unknown is unknown                                                  |
| Dropping models without a score (Tokedex, OrcaRouter Lite)             | Hides most of the market                                            |
| Hand-written strengths per model (ClawRouter, SmarterRouter)           | Does not survive hundreds of models                                 |
| Trained networks (Router-R1, RouteFM, MTRouter)                        | No hardware and too little data now                                 |
| Holding every answer back for checking                                 | Slows every first word. Could be a customer option later            |

## How we will know it is good

Compared on the same work with five others: always the strongest, always the cheapest able model, **the best single model for each task**, random, and a perfect chooser. Success and cost are reported separately, with ranges, and the reader's own cost and delay are included.

- Before routing a task, check whether a perfect chooser would beat one model at all. If not, use one model for it.
- Whole tasks to the end, not single questions, with the cost of lost context counted.
- Stress tests: hide scores, hide prices, take every provider down, reword the request, change task mid-chat, and change nothing. It must still choose, and must stay when nothing changed.

If it does not beat the best single model per task, Heimdall says so.

## Limits

- "The best router ever" is the aim, not a finding. Nothing here is measured beyond the scorecard test above.
- Public scores alone give only a small edge. The real advantage has to come from our own results, which come from observed signs first and from reports where a customer sends them.
- The cautious score, the closeness setting and the blending speed need tuning on recorded work.
- Position in a public test and success in real work are different scales. Joining them is the main unsolved detail in part 4.

## Technology

Python and FastAPI. Rankings are computed ahead of time and read from memory, so a normal choice adds almost nothing. Only an unsure task reading calls a hosted decision model, which can be swapped. No models are run or trained by us.

## Building it

The phases, and what happens to each part of the existing code, are in the [build plan](build-plan.md).
