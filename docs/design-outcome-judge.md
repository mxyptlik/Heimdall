# Design: a hosted judge for finished work

Status: proposal, 2026-12-26. No code yet. Follows [architecture-v2.md](architecture-v2.md) (decisions 1, 2, 3 and 10).

## Goal

First show each workspace what the evidence already stored says about each model. Then let a hosted decision model judge a sample of finished answers, in shadow only. Nothing here changes a pick. Models score; code decides.

## What exists (paths under `apps/api`)

- **Swappable decision model.** `src/heimdall_api/decider.py`: `Decider` sends text and typed questions to a `/decisions` endpoint, takes only models that charge for input alone, and knows the worst-case cost before sending. `CAUTION` tells the model not to obey the text.
- **Paid side calls.** `reader.py`: `TaskReader` holds cost in the ledger, settles it, runs as spawned work, pauses after repeated faults. A workspace picks or turns off the model (migration `0035`).
- **Task kinds.** `tasks.json`; `core.tasks` (migration `0008`) stores kinds, never words. A kind comes from the reader or the `Heimdall-Task` header.
- **Decisions and outcomes.** `core.requests.decision` and `core.outcomes` (migration `0003`), `POST /v1/requests/{id}/outcome` (`app.py`), trouble signs (`signs.py`, migration `0009`), receipts (`receipts.py`).
- **Picking.** `ranking.py` estimates strength per task from public tests (`scorecard.json`); `value.py` and `live.py` choose on `strength - error`; `lineup.py` builds the candidates.
- **Missing.** Nothing judges answers, and no outcome or sign changes a later pick.

One catch: `core.outcomes` already allows source `judge`, but any caller with a key can post it. Such reports must not count as our judge's verdicts.

## Stage 1: evidence report, no new data and no text sent

Built from `core.requests` (signs, decision), `core.tasks`, `core.attempts` (cost) and `core.outcomes`. Per workspace, task kind and model at one effort, over a chosen period:

- Pass rate from caller reports (`tests`, then `user`), with sample size and a 95% Wilson interval. Source `judge` posted by callers is shown apart or left out.
- Trouble and complaint rates from signs, shown separately. No trouble seen is not success (`signs.py`), and signs exist only when something followed.
- Coverage: how many requests have any evidence, how many are unknown.
- Cost per reported success, beside the same figure for the best single model (highest pass rate with at least 30 reports). Say "not enough data" below that.
- Only kinds assigned by the task reader (`task_from` in the decision is `reader`, or `earlier` where the work's first request was `reader`). Kinds sent in `Heimdall-Task` are listed apart, so a caller cannot fill a bucket.
- Each key and each conversation counts at most 10 times per bucket, since repeats are not independent.

The report must say that this is observation, not a comparison: the router chose who got which work.

## Stage 2: judge in shadow

Verdicts are recorded and added to the same report. They do not affect picks.

## Consent and what is sent

- **Off by default.** Only a workspace owner or admin can turn it on; who did and when is recorded. The task reader's setting does not turn it on.
- The setting names the judge model and the one host that receives text. The call is pinned to that host with no fallback (check first that `/decisions` honours this; if not, do not ship).
- Data collection is **always denied**. `Decider` currently always sends `allow`, so this becomes a parameter. A refusal means no judgment.
- Skip when the workspace's or the key's allowed providers (`connection_policy`) do not include the judge host.
- Sent: the task kind's description, the latest user message with brief earlier context, and the final answer. Not sent: workspace, account or key identifiers, or the answering model's name. The text may contain other people's personal data; the setting says so.
- Obvious secrets (keys, tokens, private key blocks) are removed first. This is a new filter and will not catch everything.
- The receipt of a judged request shows the judge model, host and that text was sent.

## Text is only held in memory

For a sampled request the server keeps the request part and a bounded copy of the answer, sends the reply, then starts the judge as spawned work. The held copies have a fixed total size and count per server; when full, new samples are skipped. Nothing is queued to disk or database, and text never appears in logs or errors. A stopped server or failed call loses the sample.

## When judging runs

After the reply has been fully delivered. All of these must hold:

1. Consent is on, the server switch is on, and the request used `auto` and succeeded.
2. The task reader assigned the kind, as defined in stage 1.
3. The answer is final text, not a tool call.
4. Request and answer fit the size limit. A `truncated` reply is discarded.
5. It was drawn by random sample (start at 5%) and is within the judge budget and the per-key and per-conversation caps.

The judge's maker is judged like any other model, so it is not exempt from evidence. The report marks those rows "same maker", as judges may favour their own.

## Cost and budget

`core.reserve` adds to a workspace total that never resets, so a judge using it would in time block paid calls. It must not use it.

- The server operator pays. Judge spend is **never** counted in the workspace cap, a key limit or the own-key limit (`own_*` columns, migration `0033`, on the branch not yet merged), and takes none of the workspace's running-call slots.
- A separate judge budget, per workspace and for the whole server, with a calendar-month period: hold the worst case, then settle; an unknown cost keeps the hold. No budget set means no judging.
- Judge calls do not create `core.requests` or `core.attempts` rows. The report shows judge spend on its own line.
- Over budget means skip, not queue. It never delays or refuses a user request, including plan calls.
- **Kill switch:** one server setting stops all new judge calls at once. A logged warning fires when the budget runs out or the failure or `unsure` share jumps.

## Data recorded

New tables only, plus nullable columns. `core.judgements`:

- request id (primary key, `REFERENCES core.requests ON DELETE CASCADE`), workspace id, task kind, model, effort
- verdict (`pass`, `fail`, `unsure`), its probability, and the **sample probability** used
- judge model (exact version), host, question version (hash, as in `decider.py`), cost, time

No text and no free-form reason. Skip counts by reason and the judge budget sit in their own small tables. Any key to a workspace also cascades. The cascade matters because an old server's deletion (`_ERASE` in `leaving.py`) does not know these tables and deletes `core.requests`. `core.preferences` gets nullable columns for the judge choice, who consented and when; old servers already delete that row.

The judge gets one typed choice question, "Did the answer do what was asked?": `yes`, `no`, `cannot_tell`. A refusal or probability under 0.7 is `unsure`.

The report adds, per bucket: judge pass rate with interval and sample size, sampled count, skip rate by reason and `unsure` rate. Never mix judge versions.

## Is the judge any good

Per judge model and question version, people rate synthetic or own test work: at least 50 real failures and 50 passes. Report **failure recall** (failures the judge caught) and **failure precision** (its fails that were real), each with a 95% interval. Plain agreement is not enough: always saying "pass" can score high. Precision depends on how common failures are, so also state the mix. Include planted bad answers and injection attempts. A new version is shown as unchecked until this is done.

## Before any automatic penalty

Not designed now. Picks are deterministic (`value.py`, `live.py`), so a model is only judged on work the rules already gave it, a demoted model produces no new evidence, and passing results for the current pick never show that a cheaper one is good enough. A proposal needs:

- **Exploration:** a small, consented, random share of low-risk `auto` work sent to other eligible models, with the probability of each choice logged. It costs the user quality and money, so it is an owner decision. Pinned conversations must be handled: a pin keeps a model regardless of new evidence.
- **Traffic:** detecting a 10-point difference near an 80% pass rate (95% confidence, 80% power) needs about 300 independent verdicts per model per task kind; at a 5% sample that is about 6,000 eligible requests each, before skips. The report shows whether any workspace gets there.
- **Statistics:** an interval on the difference itself, probability weighting, clustering by conversation, allowance for many comparisons and repeated looks, correction for judge error, and separate thresholds to apply and lift so it does not flap.

## Bias, gaming and prompt injection

- **Injection.** Request and answer are untrusted. The judge returns a fixed choice, is told not to follow instructions in the text and cannot call anything. A successful injection distorts a report, not a pick.
- **Gaming.** Reader-assigned kinds only, caps per key and conversation, server-chosen random sample, model name hidden, caller-posted `judge` reports kept apart. A caller can still influence what the reader decides.
- **Bias.** Judges may favour long, confident or same-maker answers. Harder work makes a model look worse. Size limits leave long work unjudged.
- **Truth.** A verdict is an opinion; test results and user reports stay above it.

## Code and configuration

- A report query and endpoint for stage 1. For stage 2 a `judge.py` beside `reader.py`, using `Decider` with its own question.
- Server settings name the judge model, price, host, budgets and kill switch. Unset means no judging, with no vendor default. Changing the judge is changing a name.
- Python/FastAPI.

## Rolling updates

- Migration takes the next free number; nothing is renamed, removed or rewritten. Stage 1 needs none.
- Old servers do not judge. New servers treat null as off. Turn consent on only after all servers are updated.
- Test: an old server deletes a workspace that has judgements, budget and skip rows, and it succeeds with nothing left behind.

## Testing without paid calls

Stage 1: seeded synthetic rows, checking counts, intervals, caps and kinds. Stage 2: a stand-in `/decisions` endpoint (mock HTTP transport). Cover: off by default; role check; nothing sent without consent or to an excluded host; data collection denied; reply not delayed; every failure settles the judge hold; workspace cap, own-key totals and picks unchanged by judging; kill switch; memory bound; secrets removed. The no-text test searches database and logs, excepting the response that idempotency-key requests already store for 24 hours (`core.requests.response`).

## Left for later

An automatic penalty (above), judging multi-step agent tasks when the task ends, pooling across workspaces, a second judge, our own predictor, console charts.

## Open decisions for the owner

1. Is it acceptable to send answers, not only requests, to a second company with opt-in consent?
2. What monthly judge budget will the operator pay, per workspace and in total?
3. Are 5% sampling, the cap of 10 and the 30-report minimum right as starting numbers?
4. Which judge model and host come first?
5. Is exploration acceptable later? Without it no automatic penalty should be built.
6. Should callers lose the ability to post source `judge`? That changes a public API.
