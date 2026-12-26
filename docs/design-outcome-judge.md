# Design: a hosted judge for finished work

Status: proposal, 2026-12-26. No code yet. Follows [architecture-v2.md](architecture-v2.md) (decisions 1, 2, 3 and 10).

## Goal

A hosted decision model looks at a small sample of finished answers and says whether each did the job. After enough samples, code uses the results to pick models. Models score; code decides.

## What exists (paths under `apps/api`)

- **Swappable decision model.** `src/heimdall_api/decider.py`: `Decider` sends text and typed questions to a `/decisions` endpoint, takes only models that charge for input alone, and knows the worst-case cost before sending. `CAUTION` tells the model not to obey the text.
- **Paid side calls.** `reader.py`: `TaskReader` holds cost in the ledger, settles it, runs as spawned work, pauses after repeated faults. A workspace picks or turns off the model (migration `0035`).
- **Task kinds.** `tasks.json`; `core.tasks` (migration `0008`) stores kinds, never words. A kind comes from the reader or the `Heimdall-Task` header.
- **Decisions and outcomes.** `core.requests.decision` and `core.outcomes` (migration `0003`), `POST /v1/requests/{id}/outcome` (`app.py`), trouble signs (`signs.py`, migration `0009`), receipts (`receipts.py`).
- **Picking.** `ranking.py` estimates strength per task from public tests (`scorecard.json`); `value.py` and `live.py` choose on `strength - error`; `lineup.py` builds the candidates.
- **Missing.** Nothing judges answers, and no outcome or sign changes a later pick.

One catch: `core.outcomes` already allows source `judge`, but any caller with a key can post it. Such reports must not count as our judge's verdicts.

## Consent and what is sent

- **Off by default**, per workspace, with its own switch. Turning on the task reader does not turn on judging.
- The setting names the judge model and says who receives text: the configured decision provider (today the base URL used by the reader, OpenRouter) and the maker or host of the chosen judge model.
- Sent: the task kind's description, the latest user message with brief earlier context, and the final answer. Not sent: workspace, account or key identifiers, or the name of the model that answered.
- Obvious secrets (keys, tokens, private key blocks) are removed first. This is a new small filter; the reader has none today. It will not catch everything, and the setting must say so.
- If the workspace has `no_training` on, the call asks the provider to deny data collection. `Decider` currently always sends `allow`, so this becomes a parameter. A refusal means no judgment.
- The receipt of a judged request shows the judge model and that text was sent.

## Text is only held in memory

The text exists while the request is being served. For a sampled request the server keeps the request part and a bounded copy of the answer in memory, sends the reply to the user, then starts the judge as spawned work. Nothing is queued to disk or database, and text never appears in logs or errors. If the server stops or the judge fails, that sample is lost; there is no retry later.

## When judging runs

After the reply has been fully delivered, never before or during it. All of these must hold:

1. Workspace has judging on; request used `auto` and succeeded.
2. A task kind is known.
3. The answer is final text, not a tool call. Half-finished agent steps are not "finished work".
4. Request and answer both fit the size limit. Cut text is not judged, and a `truncated` reply is discarded.
5. The judge is not from the same maker as the answering model (self-preference).
6. It was drawn by random sample (start at 5%) and is under the daily limit and a small cap on judge calls running at once on this server.

## Cost and the spending limit

- Each judgment is a ledger row with API name `task-judge`: reserve worst case, then settle, as the reader does. It is visible in usage and counts against the workspace cap.
- Default limit: 100 judgments per workspace per day.
- Judging is skipped, not queued, when spend is above 80% of the cap or the key's limit, or when the workspace is near its limit of running calls. It must not take the last slot or money a user request needs.
- It never blocks or delays a user request, including calls on a subscription plan. A plan answer can still cause a paid judge call, and the setting says this.

## Data recorded

One new table, `core.judgements`, additive only:

- request id (primary key), workspace id, task kind, model, effort
- verdict: `pass`, `fail` or `unsure`; the judge's probability
- judge model (exact version answered), question version (hash, as in `decider.py`), time

No text and no free-form reason. Cost stays in the ledger. Rows go when their request's records are deleted. One new nullable column on `core.preferences`, `judge`: null means off.

The judge is asked one typed choice question: "Did the answer do what was asked?" with `yes`, `no`, `cannot_tell`. A refusal or a probability under 0.7 is `unsure` and is not counted.

## How results change picks

Two stages, each with its own switch. **Stage 1, shadow:** record and report only. **Stage 2** changes picks, and starts only after the check below passes.

- Scope: one workspace, one task kind, one model at one effort. No pooling across customers.
- Window: the last 30 days, at most the newest 200 verdicts, one judge model and question version at a time. Never mix them.
- Minimum: 30 counted verdicts for that model, and 30 for the other models on that task together. Below that, nothing changes.
- Rule: if the upper 95% bound of the model's pass rate is more than 10 points below the others' pass rate, subtract a fixed penalty (start at 0.5 on the ranking's scale) from its strength for that task.
- **Demote only.** Judge results never raise a model above its public evidence, and never relax eligibility, privacy, price limits, pins or the high-risk list. If every candidate is penalised, the penalty is ignored.
- Old verdicts age out of the window, so a demoted model is tried again.
- The receipt says when a penalty applied, with sample count and pass rate.

Counts are computed in code from the table and cached for a few minutes. No training and no background job.

Check before stage 2: a person rates at least 100 judged pairs from synthetic or own test work, and the judge agrees on 80% or more, including most of the failures. Also run planted bad answers and injection attempts.

## Bias, gaming and prompt injection

- **Injection.** Request and answer are untrusted. The judge returns only a fixed choice, is told not to follow instructions in the text, and cannot call anything. The most a successful injection can do is pass a bad answer (no penalty, same as today) or fail good ones, which the sample minimum, the bound and the capped penalty limit to one workspace.
- **Gaming.** Caller-posted outcomes are not mixed in. Model identity is hidden from the judge. Only a random sample is judged, chosen by the server.
- **Bias.** Judges may favour long, confident or same-maker answers. Unequal difficulty can make a strong model look worse because it gets the hard work; compare only within a task kind, and watch this in stage 1. Size limits leave long work unjudged.
- **Truth.** A verdict is an opinion, not proof. Test results and user reports stay above it (`signs.outcome_of` already orders them).

## Code and configuration

- A new `judge.py` beside `reader.py`, using `Decider` with its own question. Changing the judge is changing a name.
- Server settings `HEIMDALL_JUDGE` and `HEIMDALL_JUDGE_USD_PER_MILLION`, like the reader's. Unset means the feature does not exist. It must not default to one vendor's model. A second provider later needs only another class with the same send and read methods.
- Python/FastAPI. The only new route work is the workspace setting.

## Rolling updates

- Migration takes the next free number: one new table, one nullable column. Nothing renamed, removed or rewritten.
- Old servers ignore both and do not judge. New servers treat null as off.
- Roll out to all servers before anyone can turn it on. Rolling back leaves unused rows and changes nothing.

## Testing without paid calls

A stand-in `/decisions` endpoint (mock HTTP transport, as for the reader) with synthetic text. Cover: off by default; nothing sent without consent; reply is not delayed by a slow judge; every failure settles or releases its hold; skip rules; secrets removed; no text in the database or logs; verdict parsing and refusal; the pick is unchanged at 29 samples and changed at 30 when bad; demote-only; expiry; mixed versions ignored; old and new servers on one database.

## Left for later

Judging multi-step agent tasks when the task ends; raising a model on good results; pooling across workspaces; two judges for disagreement; deliberately trying other models to get comparisons; our own predictor; console charts.

## Open decisions for the owner

1. Is it acceptable to send answers, not only requests, to a second company with opt-in consent?
2. Who pays: the workspace (proposed) or the server operator?
3. Are the starting numbers right: 5% sample, 100 per day, 30 samples, 10 points, 30 days?
4. Which judge models to offer first, and must their terms forbid keeping text?
5. Should results ever be pooled across workspaces, with separate consent?
6. Should callers lose the ability to post source `judge` to the outcome endpoint? That changes a public API.
