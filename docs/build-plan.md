# Heimdall build plan

**Status, 2026-12-23: proposed. Not approved, nothing here is built.** It delivers [the design](redesign.md).

## The end, before we begin

Someone with any agent changes one address and one key. Nothing else.

- Their agent keeps working, with images, tools and live streaming.
- Each piece of work goes to the model that suits it and stays there while the work continues.
- When a model gets stuck, another takes over without anyone asking.
- If a provider goes down, work carries on.
- Spending never passes the limit they set.
- For any request they can open a page that says which model, why, what was rejected, what it cost and how it went.
- Once a month they see an honest comparison with the best single model, even when Heimdall lost.
- The longer they use it, the better it fits their work.

**What we can see clearly:** most of these parts exist somewhere in the routers we read, never all together, and the foundation is already ours.

**What we cannot see yet:** whether choosing per task beats one good model on real work. No design can answer that. So there are two points where we check and may stop.

## The parts we have

### Stays

| Part                                 | Where                                                 | Why                                       |
| ------------------------------------ | ----------------------------------------------------- | ----------------------------------------- |
| Spending limit: hold, then settle    | `ledger.py`, `money.py`, `books.py`                   | Does not depend on how a model is chosen  |
| Making the call and streaming        | `calls.py`, `sse.py`                                  | Same                                      |
| Accounts, keys, sign-in, invitations | `access.py`, `people.py`, `signin.py`, `mail.py`      | Same                                      |
| Receipts                             | `receipts.py`                                         | Gains fields, keeps its shape             |
| Database and its history             | `migrations/`                                         | New tables are added on top               |
| Scorecard                            | `lab/scorecard.py`, `src/heimdall_api/scorecard.json` | 770 models. The raw material for rankings |
| Test lab                             | `lab/`                                                | Used for both checkpoints                 |
| The console's workspace pages        | `apps/web/src/app/workspaces`                         | Already use the Python service            |

### Changes

| Part                                         | Now                                                                             | Becomes                                                                                                 |
| -------------------------------------------- | ------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| Request formats, `formats.py`                | **Text only. Images and files are refused, and so is any field we do not list** | Images and files where a model takes them; unknown fields tolerated. The largest barrier to "any agent" |
| Finding the conversation, `session_key`      | A session id if sent, plus the first message                                    | Also reads trace and conversation standards                                                             |
| Outcome reports, `/v1/requests/{id}/outcome` | Exists; success or failure only, and nothing learns from it                     | Also takes the standard event; adds observed signs and "unknown"                                        |
| Provider connection, `provider.py`           | Rests a model for 30 seconds after a failure, remembered by one server          | Rest time depends on the fault, shared by all servers                                                   |
| Task reader, `decider.py`                    | Asks about exam subjects and difficulty; not used live                          | Asks about kinds of work, and "same task or new?"                                                       |
| Decision log                                 | Records what was considered                                                     | Also move reasons, evidence used and chance of being chosen                                             |
| SDKs, `sdk/`                                 | Call the old gateway's own addresses                                            | Not needed: standard clients work. At most a small helper for reporting                                 |

### Goes

| Part                                                  | Why                                                        | When                                                                                                                                                                                                |
| ----------------------------------------------------- | ---------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `routing.py`                                          | One long rule that knows nothing about the task's evidence | Replaced in phase 3                                                                                                                                                                                 |
| `pool.json`, `pool.py` task lists                     | Good models per task written by hand, as estimates         | Replaced in phase 3                                                                                                                                                                                 |
| Exam-style kinds in `decider.py`                      | Subjects, not tasks                                        | Replaced in phase 3                                                                                                                                                                                 |
| Old gateway `apps/gateway`, and packages only it uses | Carries no traffic                                         | **Still needed.** Checked 2026-12-23: sign-in and about 20 console and admin pages call it, and so do CI and the Docker setup. The owner allows deleting it once nothing needs it, which is phase 8 |
| Console pages that depend on the old gateway          | No Python service behind them                              | Reviewed in phase 8; same rule                                                                                                                                                                      |

### Built new

Task list, rankings, gates, value rule, moments, stuck detector, move check, observed signs, learning, comparison report, "why this model" page.

## The phases

A phase is finished only when its test passes through the real server, or for phase 1 through the lab. No paid calls until a checkpoint, and only with approval.

| Phase                   | What you can do at the end                      | Finished when                                                                                                                                                                            |
| ----------------------- | ----------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **1. Know the models**  | Ask "which model for this task, and why?"       | Every task gives a full order. It still does when scores are hidden at random and prices removed. Every rejection has a name                                                             |
| **2. Let any agent in** | Point any agent at Heimdall                     | Unmodified OpenAI and Anthropic clients work with tools, images and streaming. The Open Responses tests pass for what we support, and the gaps are listed. No agent is named in the code |
| **3. Choose live**      | `auto` picks by task                            | Task reader, gates, ranking and value rule run in a real request. With the reader switched off or broken, a choice still comes                                                           |
| **Checkpoint A**        | Decide whether to go on                         | See below                                                                                                                                                                                |
| **4. See how it went**  | Every request has a result with its source      | On recorded conversations from several different agents, with no help from them, trouble is spotted. False alarms are counted and reported                                               |
| **5. Stay and move**    | One task stays on one model; stuck work moves   | On recorded conversations: stays when nothing changed, moves when the task changed or it got stuck, never inside a tool call, and lost context is counted                                |
| **6. Learn**            | Rankings improve from real use                  | In a simulation with a known best model, it finds it, recovers from bad luck, and never treats "unknown" as success                                                                      |
| **Checkpoint B**        | The honest answer                               | See below                                                                                                                                                                                |
| **7. Show it**          | Customers see choices, costs and the comparison | A new person connects an agent and finds out why a model was chosen, without help                                                                                                        |
| **8. Go live**          | Real customers                                  | Hosting, monitoring, backups and restore tested; website claims match what is true; console pages reviewed                                                                               |

**Phase 2 status, 2026-12-23: built, two checks open.** The official OpenAI and Anthropic clients, unmodified, work with tools, images and streaming against a stand-in provider, and no agent is named in the code. Open: the official Open Responses tests have not been run (they need a download and a real model), and no image or file has been sent to a real provider. The [gaps are listed](../apps/api/README.md#formats).

**Phase 1 status, 2026-12-23: built, passes its test.** 36 tasks, all of the scorecard's 770 models, a full order for every task, also with 80% of scores and 30% of prices and facts removed. It is not connected to live requests; that is phase 3. How close to the best counts as "close" is a setting that has not been tuned.

**Phase 3 status, 2026-12-24: built; the task reader is untried on real requests.** `auto` runs the gates, ranking and value rule on live requests, with each customer's own model list, and still chooses with the reader off or broken. Everything ran against a stand-in provider. `routing.py` and the `pool.json` table were kept, not replaced: the evaluation lab uses them through `HEIMDALL_POOL_FILE`. Open: the reader has not met a real decision model, the pass mark, closeness and tokens per effort level are guesses, and there is no page for choosing models.

**Red team, 2026-12-24: one wide round done, serious breaks fixed.** What broke and what was left is in [brain.md](../brain.md). It ran against stand-ins, so it says nothing yet about real providers.

Phases 1 and 2 do not depend on each other. Phase 4 comes before 5 because moving a stuck agent needs to know it is stuck.

### Checkpoint A: is there anything to gain?

**Early warning from phase 1.** On 49 public tests with at least 8 models, the model that was strongest on everything else also came first in 31. So the gain from routing is more likely to be **the same quality for less money** than better answers. This is a rough count on public tests, not a verdict.

First free, on public results: for each task, could a perfect chooser beat the best single model, and by how much? Then a small paid test, priced and approved first.

- **If yes:** go on.
- **If only for some tasks:** route those, and use one model for the rest.
- **If no:** stop and rethink. Heimdall could still be worth having for limits, receipts and backup, but the pitch would change.

### Checkpoint B: does the whole thing work?

Whole agent tasks from start to finish, against: the strongest model, the cheapest able one, the best single model per task, random, and a perfect chooser. Success and cost are separate, and lost context and our own calls are included.

## Decisions needed from the owner

| Decision                                                                               | Needed before             |
| -------------------------------------------------------------------------------------- | ------------------------- |
| ~~The best-value rule~~ Decided 2026-12-24, see [the design](redesign.md#5-best-value) | Phase 3                   |
| Money for the small paid test                                                          | Checkpoint A, second half |
| Hosting, email and sign-in accounts                                                    | Phase 8                   |
| What to delete                                                                         | Any time                  |

## Biggest risks

1. **One strong model may be as good.** Checkpoint A exists to find out early.
2. **Silent agents teach slowly.** Observed signs show trouble better than success.
3. **Recognising the task from any agent's request** is unproven. A wrong reading must do little harm, which is why rankings are blended when unsure and the general ranking is the fallback.
4. **Public scores age.** The scorecard needs regular refreshing.
5. **One provider.** Everything goes through OpenRouter today. Another connection can be added behind the same part later.
