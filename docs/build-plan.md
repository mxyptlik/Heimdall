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
| Scorecard                            | `lab/scorecard.py`, `src/heimdall_api/scorecard.json` | 708 models. The raw material for rankings |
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
| SDKs, `sdk/`                                 | Call the old gateway's own addresses                                            | **Deleted 2026-12-24.** Standard clients work, and a test runs the published examples                   |

### Goes

| Part                                                  | Why                                                        | When                                                                                |
| ----------------------------------------------------- | ---------------------------------------------------------- | ----------------------------------------------------------------------------------- |
| `routing.py`                                          | One long rule that knows nothing about the task's evidence | Replaced in phase 3                                                                 |
| `pool.json`, `pool.py` task lists                     | Good models per task written by hand, as estimates         | Replaced in phase 3                                                                 |
| Exam-style kinds in `decider.py`                      | Subjects, not tasks                                        | Replaced in phase 3                                                                 |
| Old gateway `apps/gateway`, and packages only it uses | Carries no traffic                                         | **Deleted 2026-12-24** at the owner's request. Kept at the git tag `old-typescript` |
| Console pages that depend on the old gateway          | No Python service behind them                              | Kept. They do not work until they are connected to the new server                   |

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

**First real agent, 2026-12-24, on free models only.** OpenCode 1.3.4 fixed a small bug through `auto`, with five requests that all stayed on one model, and the tests passed afterwards. One short request in each of the three formats also got a right answer from a real model. Nothing was spent. It says nothing about choice or savings: only two free models were allowed, and neither has published scores in our file. Seven of the twelve free models are refused by our own privacy rule, and most of the others were too busy to answer.

**The same agent with the task reader on, same day, also free.** The reader named the work `change-codebase`, and a second message in the same conversation was read correctly and stayed on the same model. Three faults were found and fixed:

- The reader saw only the latest message. On ten made-up follow-ups such as "continue", two readers got 5 right each. With the first message and the latest few before it, they got 9 and 10.
- A conversation forgot its task from the third request on, so later choices no longer knew the kind of work.
- A refusal by the privacy rule did not say so. It is now `NO_PRIVATE_HOST`.

**Owner decisions, 2026-12-24:**

- The task reader is Heimdall's own tool, so a customer's model lists do not apply to it. It is always a decision model, and which one can be swapped in the settings.
- Whether to refuse companies that store prompts or train on them is each customer's choice, off by default. It is about the models that answer the customer and never about Heimdall's own decision model. It replaces a rule for the whole server that nobody had asked for. It has a switch on the workspace page.
- The first full tests run on free models.
- To improve itself, Heimdall keeps what kind of work each request was and whether new work had started (`new_task`, `task_before`), besides the choice and its result. It does not keep the text of requests.
- Heimdall is most likely to be an open source project, not a product.
- No compaction of conversations for the decision model.

**A project whose work changes, 2026-12-24, all twelve free chat models, nothing spent.** One OpenCode session: fix a bug, make a front end, restyle it, write SQL, write an email. All five were done, and the project's own tests passed. The front end was read as new work and moved to a stronger model. After that it stayed on one model, except where that model was busy. The SQL message was not read, because the free decision model was busy, so the earlier task was kept. Eight small questions with known answers were all right, but nearly everything was answered by one model, because the others were busy or broken. So this shows that the parts work together, not that the choices are good.

**Correction: not all of the comparisons below were free.** `parallel/decisions-fast` costs nothing per token but $0.001 for each request, which was missed. About 240 requests cost $0.24. The agent runs above used only models that are free in every way. Heimdall now refuses a decision model that charges per request, because its hold would not cover that.

**How much history the decision model needs, 12 messages of one made-up project, four decision models.** Latest message only: 7 or 8 right. The first message and the latest few: 11 or 12. The whole conversation with tool output, up to 11,000 tokens: 11 or 12 as text, and 8 to 12 as chat messages. So a short form is enough.

**Very long sessions, 12 made-up ones that began with something unrelated, three decision models.** Right answers per model:

| What the decision model sees                | Right of 12 |
| ------------------------------------------- | ----------- |
| Latest message only                         | 5, 5, 5     |
| First message and the latest few            | 7, 8, 8     |
| Latest few                                  | 7, 8, 8     |
| Latest few, and the task Heimdall remembers | 11, 12, 11  |

So the first message is no longer sent, and the remembered task is. It is one word that is already kept, so no history has to be stored or summed up. The 12-message project then gave 12, 12 and 11. With a wrong task remembered on purpose, new work was still seen every time, and 4 of 6 follow-ups were put right. These are small, made-up samples.

**One question or two, 120 labelled messages in 12 made-up sessions, three free decision models.** Half of the sessions were kept aside until a design was chosen. "Is this new work?" and "what kind of work?" are asked in one call. In the layered rule the remembered task stays unless the first answer is "new". With the latest four messages and the remembered task:

| Decision model | Rule       | Right task | Changed kind mid-work (to a wrong kind) | Stayed on a wrong kind |
| -------------- | ---------- | ---------- | --------------------------------------- | ---------------------- |
| pplx-flash     | kind alone | 112 of 120 | 15 (3)                                  | 4                      |
| pplx-flash     | layered    | 111 of 120 | 1 (0)                                   | 7                      |
| pplx           | kind alone | 116 of 120 | 15 (3)                                  | 1                      |
| pplx           | layered    | 114 of 120 | 0 (0)                                   | 5                      |
| lingdt         | kind alone | 102 of 120 | 21 (13)                                 | 4                      |
| lingdt         | layered    | 101 of 120 | 11 (8)                                  | 10                     |

- **Built: the layered rule**, the owner's idea. It names the task about as well and changes kind mid-work far less often. Most of those changes were to a kind that also fitted, such as a bug in a web page. The price is that it misses some new work: 7 of 44 for both pplx models, mostly requests to turn the last result into something else, such as "now in Spanish". On the first half alone it looked slightly worse than the kind alone, and on the half kept aside slightly better, so it was chosen after seeing both halves and has no unseen test of its own.
- Asking whether new work starts also finds new work of the same kind, such as a second email, which the kind cannot show.
- Two, four or eight messages, or only the user's own, made little difference once the task was remembered. A remembered task that was wrong did little harm.
- Only the first question needs the conversation. From the latest message alone, "what kind?" was right for 41 and 42 of the 44 pieces of new work, against 40 and 43 with context, so separate contexts would gain little.
- The choice of decision model matters more than the design: lingdt was clearly weaker.
- **Few-shot examples help a little; a third answer does not.** Tested on the same 120 messages and on 72 new ones from 8 sessions, written before any example. Both pplx models together, so out of 384:

  | Design, all with the latest four messages             | Right task | New work of another kind seen | New work of the same kind seen | False alarms |
  | ----------------------------------------------------- | ---------- | ----------------------------- | ------------------------------ | ------------ |
  | Two answers (same, new)                               | 359        | 89 of 106                     | 32 of 42                       | 6 of 236     |
  | Two answers and 11 examples (built)                   | 367        | 97 of 106                     | 35 of 42                       | 6 of 236     |
  | Three answers (same, next, unrelated) and 11 examples | 365        | 95 of 106                     | 29 of 42                       | 6 of 236     |
  | The same, and an example for most kinds               | 368        | 96 of 106                     | 29 of 42                       | 6 of 236     |

- Three answers without examples were tried on part of this and gave more false alarms. Eight or twelve messages, or only those of the current task, gave no gain over four. These gaps are small enough that some may be chance.
- **"Does it use what was just made?" is asked as a third question instead** (pplx-flash only). It left the other answers unchanged on the 72 new messages and told a next step from unrelated work in all 26 cases where new work was seen. It is recorded, not acted on.
- **Tried and rejected:** treating "same, but uses the result, and another kind" as new work. It was right 72 of 72 times on the messages it was shaped on, but on the other 120 it doubled false alarms from 3 to 6 and got 111 tasks right instead of 112.
- **Considered and rejected: a bonus for the model used most for a kind of work in a session.** How often a model was used shows what Heimdall chose, not how well it went. The best value also changes as a conversation grows: from 8,000 to 180,000 tokens the choice changed for 26 of 36 kinds, and keeping the early one would cost about 1.8 times as much in the middle case and 5.6 times at worst. Conversations already stay on their model while it is good enough. The log keeps reported results per task and model, so a bonus for work that went well can be tested later.
- Not shown: real conversations. The sessions and their labels were written for this test. The finished version has not yet held one with real models, because OpenRouter's daily allowance for free models ran out.

Two more changes came out of this: up to three backups are tried instead of one, and up to ten for a customer who refuses training, because which models have a private host is only found by asking.

**Three real agents, 2026-12-24, with a stand-in for the model, nothing spent.** Claude Code 2.1.353, Codex 0.179.0 and OpenCode 1.3.4 each connected with only the address, key and model name changed. Each changed a file with its own tools, ran a check and finished, and stayed on one model. Claude Code used the Messages format, Codex Responses and OpenCode Chat. Codex did the work in 5 seconds, but its program did not close afterwards on Windows, and its own Windows sandbox had to be off. This shows that they connect, not how well a real model does.

**A crowd, 2026-12-24, with a stand-in for the models, nothing spent** (`tests/test_crowd.py`). Each person holds a six-turn conversation with tools, in one of the three formats, and the two most used models go down part way. All start in the same moment, on one two-core computer that also runs the database, the stand-in and the crowd:

| People | Answers | Half within | 95% within | Chosen without the kind of work | Told to try again |
| ------ | ------- | ----------- | ---------- | ------------------------------- | ----------------- |
| 30     | 170     | 2.1 s       | 3.4 s      | 0                               | 0                 |
| 200    | 1,175   | 13.7 s      | 28.3 s     | 406                             | 314               |

- Every answer had its own receipt, no team could read another's, and each team's bill matched its answers exactly. One team had a small cap and never passed it.
- Nobody was moved inside a task except when their model was down. In a later run on GitHub, the team with the small cap was also moved once to a cheaper model when its money ran low, as intended.
- With 200, 34 readings were cut off and counted at their most, since they may have been billed. So a bill can be a little too high under great load, never too low.
- The limit is computing: one choice takes about 33 ms, so one server makes about 10 a second here. With little load, Heimdall adds about 0.03 s for a named model and 0.1 s for `auto` with the reader. When the kind of work is not read, the strong default is used, which costs more. More server processes, or a faster choice, would raise this.

Not tried yet: Claude Code and Codex with real models, Pi, longer work, and any paid model.

**Phase 1 status, 2026-12-23: built, passes its test.** 36 tasks, all of the scorecard's 770 models (708 since 2026-12-25, when 48 embedding and 14 reranking models were removed), a full order for every task, also with 80% of scores and 30% of prices and facts removed. It is not connected to live requests; that is phase 3. How close to the best counts as "close" is a setting that has not been tuned.

**Phase 3 status, 2026-12-24: built; tried on free models only.** `auto` runs the gates, ranking and value rule on live requests, with each customer's own model list, and still chooses with the reader off or broken. The tests run against a stand-in provider. `routing.py` and the `pool.json` table were kept, not replaced: the evaluation lab uses them through `HEIMDALL_POOL_FILE`. Open: only one decision model is set at a time, so tasks go unread while it is busy; the pass mark, closeness and tokens per effort level are guesses, and there is no page for choosing models.

**Phase 4 status, 2026-12-24: built and tested on real failures. It misses most of them.** The request after an answer shows what became of it, so each answer is judged by the next request (`signs.py`, migration 0009, meanings in the [API guide](../apps/api/README.md#receipts)). Checked so far:

- Made-up conversations in all three formats: every kind of trouble is seen, and good work, progress, dead services and reading code about errors are left alone.
- Real recordings: 32 steps of OpenCode on free models, with no false alarm. They held no real trouble.
- Complaints, with pplx-flash on 192 made-up messages: all 15 clear ones seen, 3 false alarms among 169 others. The rule that a fault reported as new work is not a complaint was added after seeing these, and removed 9 of 12 false alarms. 8 messages were too unclear to count.

**On real failures:** 3,149 recorded runs from the 9 agents whose steps we have, from the public [Terminal-Bench 2.0 recordings](https://huggingface.co/datasets/yoonholee/terminalbench-trajectories), where a test says whether each job was solved. `stuck` or `repeating` was seen in 5% of the 1,777 failed runs and in 3% of the 1,372 solved ones. So about 95 of 100 failures show no such sign: the agent believes it is done and is wrong. Runs with a sign failed 66% of the time, against 56% without, so a sign is weak evidence.

- `repeating` now needs four times instead of three, and waiting on a silent terminal no longer counts. At three, solved runs were caught almost as often as failed ones. This was chosen on half of the jobs and checked on the other half; there it was seen in 14 of 1,895 runs, 13 of them failed. It is rare.
- Stricter ways to compare errors, and counting errors in a row, were tried and were no better.
- These recordings cannot test `bad_call`, `cut_off`, `empty` or `complaint`.

**Proposed fix, tested 2026-12-24, not built: let the decision model judge the finished work.** It gets the job and the last 12 steps with their outputs (about 2,300 tokens), and answers four questions: would a strict test pass, how well was the result proven, is a problem still open, did the agent give up. The four shares are averaged. The cut-off was set on half of the jobs and checked on the other half, with free models on the same recordings:

| Way of noticing                                 | Failures noticed | Good runs wrongly flagged |
| ----------------------------------------------- | ---------------- | ------------------------- |
| Signs, as built                                 | 5%               | 3%                        |
| Judge (pplx), unseen jobs, 297 runs             | 64% (53% to 74%) | 8%                        |
| Judge (pplx-flash), unseen jobs, 299 runs       | 56% (47% to 65%) | 7%                        |
| Judge (pplx), stopped halfway, unseen, 172 runs | 39% (27% to 50%) | 14%                       |

- Eleven simple measures (length, errors at the end, admitting words, checks) scored 0.45 to 0.63, where 0.50 is a coin toss. The judge scored 0.90 on unseen jobs.
- Results differ by agent: 24 of 30 failures for mini-swe-agent, 12 of 28 for openhands, 1 of 6 for deepagent-harbor.
- Runs whose last steps had text missing in the recordings were left out. This is terminal work only, and a public benchmark that the judge may know. Published tests found judges weak on customer-service work ([arXiv 2606.09863](https://arxiv.org/abs/2606.09863)), so other kinds of work need their own check.
- **Earlier results redone with these rates**, with models chosen on half of the jobs and judged on the rest, and false alarms paid for: a cheaper model first and another on failure gave the same result as the one best model at 41 against 53 cents (mini-swe-agent), 43% against 41% at 54 against 69 cents (openhands), and no gain (terminus-2). This is stricter than the table under Checkpoint A, which picked the pair on the data it was judged on.
- Learning the best model per job from the judge's results solved 64%, 45% and 52% (terminus-2, mini-swe-agent, openhands), against 71%, 51% and 59% from real test results, and 39%, 31% and 32% from the signs. The one best model, known from real tests, solved 64%, 42% and 52%. So real results stay the best source, and the judge fills in where there are none.
- It would need tool output to be sent to the decision model, which is left out today.

**What follows:** `no_trouble_seen` really must never count as success, and learning cannot rest on these signs. It needs results from tests, users or a judge. **Still open:** OpenTelemetry's evaluation event as a way to report them.

**Red team, 2026-12-24: one wide round done, serious breaks fixed.** What broke and what was left is in [brain.md](../brain.md). It ran against stand-ins, so it says nothing yet about real providers.

Phases 1 and 2 do not depend on each other. Phase 4 comes before 5 because moving a stuck agent needs to know it is stuck.

**Companies and open sign-up, added by the owner on 2026-12-24. To be built after checkpoint B and before phase 7**, because expense reports need to know which teams make up a company. Today a workspace stands alone, nothing links several to one company, and only someone invited can make an account. To build:

- A company above workspaces. Each team is a workspace in it, and people belong to the company as well as to their teams.
- Company roles, kept apart from the four workspace roles.
- Sign-up without an invitation, which creates a company and its first workspace.

It is finished when a new person signs up, makes two teams and invites someone to one of them, and that person cannot see the other.

**Expense reports, added to phase 7 by the owner on 2026-12-24. Wanted, but not a priority now.** Today each request keeps its model, tokens and cost, and each workspace has one running total against its cap. Missing:

- Which API key made each request. It is not saved, so spending cannot be split by key or person, and requests made before it is saved can never be traced. This part is small and comes first.
- Spending by workspace, key, person, model, task and period, with a page and a download.
- Caps by month and by key, and a warning before a cap is reached.

### Side work, 2026-12-24: keys, log and speed

- **Keys** have their own permissions, models, spending limit, requests per minute and expiry, and can be paused or replaced. Limits are checked in the same step that holds the money.
- **Log of requests** on the workspace's pages and at `GET /v1/requests`. Requests refused before a model was chosen are not in it.
- **Speed:** choosing took 33 ms and now takes about 0.3 ms. The first request of a new kind takes about 13 ms. On 2,600 random requests every decision was the same as before.

| Crowd, stand-in models, two-core computer | Before | After  |
| ----------------------------------------- | ------ | ------ |
| 30 people, time for everything            | 15.3 s | 8.4 s  |
| 200 people, time for everything           | 116 s  | 46.5 s |
| 200 people, half answered within          | 13.7 s | 5.6 s  |
| 200 people, told to try again             | 314    | 1      |

### Checkpoint A: is there anything to gain?

**Early warning from phase 1.** On 49 public tests with at least 8 models, the model that was strongest on everything else also came first in 31. So the gain from routing is more likely to be **the same quality for less money** than better answers. This is a rough count on public tests, not a verdict.

First free, on public results: for each task, could a perfect chooser beat the best single model, and by how much? Then a small paid test, priced and approved first.

**Free half, run 2026-12-24: there is room to gain, but public scores alone do not prove that Heimdall takes it.** `python -m lab gain` hides each of 18 public tests in turn, lets every way choose without it, then looks at the hidden scores. "Behind the best" is in units of the usual spread between models, so lower is better. Cost is against the strong model, in the middle test, at list prices.

| Way of choosing      | Behind the best, test hidden | Cost | Behind the best, test visible | Cost |
| -------------------- | ---------------------------- | ---- | ----------------------------- | ---- |
| One strong model     | 0.50                         | 100% | 0.49                          | 100% |
| One good-value model | 0.76                         | 44%  | 0.75                          | 44%  |
| Heimdall, best       | 0.42                         | 100% | 0.05                          | 100% |
| Heimdall, balanced   | 0.93                         | 56%  | 0.37                          | 44%  |
| Heimdall, save       | 0.91                         | 44%  | 0.53                          | 25%  |
| Perfect chooser      | 0.00                         | 100% | 0.00                          | 100% |

- Hidden is too harsh, because Heimdall does see these scores in use. Visible is too kind, because the same scores choose and judge. The truth is between, and that range runs from "worse than one good-value model" to "clearly better at the same price".
- With every test by the same people hidden, all ways but the perfect ones did about the same.
- For kinds of work without a public test of their own, choosing by task has shown no gain. One good-value model is as good there.
- Few tests, wide ranges, and 14 of the 18 come from one site where people vote on designs and apps. "One strong model" is the strongest that took each test, so it is not always the same one.
- **So:** the gain has to be shown on real work and has to come from our own results. The paid test must include one good-value model as a rival, not only the strongest.

**On real jobs, run 2026-12-24 on the same recordings:** 89 terminal jobs, about 5 tries per model, compared only within one agent. Prices are what the runs were recorded to cost.

| Agent          | Models | One best model solves | Best model per job, known from earlier tries | Gain      |
| -------------- | ------ | --------------------- | -------------------------------------------- | --------- |
| mini-swe-agent | 13     | 41%                   | 51%                                          | +9 points |
| terminus-2     | 32     | 64%                   | 70%                                          | +6 points |
| codex          | 8      | 62%                   | 67%                                          | +5 points |

- **There is something to gain.** Choices were made on some tries and judged on the others, so this is not luck within one try. It is what results on the very same job can give, so a real chooser will get less.
- **Our kinds of work do not capture it here.** The free decision model gave each job a kind, and the job being chosen for was hidden. Choosing the best model for the kind changed the share solved by -1 (codex), -5 (mini-swe-agent) and -5 points (terminus-2). Choosing the cheapest good model for the kind looked much better once (mini-swe-agent, 43% against 30% at the same price), but at most other settings, and for the other agents, made-up kinds did as well. 39 of the 89 jobs were all "write code", so the kinds may be too broad, or there may be too few jobs.
- **Moving after a failure could pay, if the failure is noticed.** On terminus-2, DeepSeek V3.2 first and Claude Opus 4.6 when it fails would solve 69% for 40 cents a job, against 63% for 50 cents with Opus alone. With only about 6% of failures noticed, the gain is gone on all three agents tried. The pair was picked on the same data and the second model starts afresh, so this is the most it could give.
- One benchmark, terminal work only, and older models. It says nothing yet about other kinds of work.
- **So:** knowing whether the work succeeded is worth more than finer choosing up front. Phase 6 depends on it.

- **If yes:** go on.
- **If only for some tasks:** route those, and use one model for the rest.
- **If no:** stop and rethink. Heimdall could still be worth having for limits, receipts and backup, but the pitch would change.

### Checkpoint B: does the whole thing work?

Whole agent tasks from start to finish, against: the strongest model, the cheapest able one, the best single model per task, random, and a perfect chooser. Success and cost are separate, and lost context and our own calls are included.

## Decisions needed from the owner

| Decision                                                                                  | Needed before             |
| ----------------------------------------------------------------------------------------- | ------------------------- |
| ~~The best-value rule~~ Decided 2026-12-24, see [the design](redesign.md#5-best-value)    | Phase 3                   |
| Money for the small paid test                                                             | Checkpoint A, second half |
| Who pays for a new sign-up's calls, and its first spending cap                            | Open sign-up              |
| Whether a company has its own cap above its teams' caps                                   | Companies                 |
| Hosting, email and sign-in accounts                                                       | Phase 8                   |
| ~~What to delete~~ Decided 2026-12-24: the old TypeScript except the console and frontend | Done                      |

## Biggest risks

1. **One strong model may be as good.** Checkpoint A exists to find out early.
2. **Silent agents teach slowly.** Observed signs show trouble better than success.
3. **Recognising the task from any agent's request** is unproven. A wrong reading must do little harm, which is why rankings are blended when unsure and the general ranking is the fallback.
4. **Public scores age.** The scorecard needs regular refreshing.
5. **One provider.** Everything goes through OpenRouter today. Another connection can be added behind the same part later.
