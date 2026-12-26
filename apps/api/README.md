# Heimdall API

The Python gateway. Plan: [architecture v2](../../docs/architecture-v2.md). It has a hard spending cap, safe retries, live streaming, tool calls, a choice of model for each kind of work with a receipt, and workspaces with keys, Google sign-in and limits. What is still missing is at [the end](#not-built-yet).

## Formats

| Path                   | Works with               |
| ---------------------- | ------------------------ |
| `/v1/chat/completions` | OpenAI Chat clients      |
| `/v1/messages`         | Anthropic clients        |
| `/v1/responses`        | OpenAI Responses clients |

Requests and replies pass through unchanged, so tool-call ids and thinking blocks survive.

**Images and files** work in all three formats, by link or inline, up to 32 MB a request. `auto` picks only models that can read them. The spending hold uses the most one image can cost where the maker publishes it. For files, and for models without a published figure, it holds the model's whole context window, so a file needs more room under the cap than it will normally cost.

**Fields Heimdall does not know** are left out, not refused, so a newer client keeps working. Their names are in the `Heimdall-Ignored` reply header and on the receipt. A field is refused by name only if leaving it out would change the answer or passing it on could cost more than the hold.

**Not supported yet:** sound and video, tools run by the provider (web search, or Anthropic's own bash and text editor), conversations stored by the provider (`previous_response_id`), files uploaded earlier and sent by id, and `/v1/messages/count_tokens`. Provider tools are left out if the request has other tools, and refused if not. `document` blocks work only with Claude models. No image or file has been sent to a real provider yet, and the official Open Responses test suite has not been run.

Closing a stream stops the provider call. Closing a non-streamed call does not: it finishes and its cost is recorded. A stream the provider cuts off ends with an error event, so it never looks complete.

## Connect an agent

Give the agent Heimdall's address, a workspace key, and the model name `auto`. Tested on 2026-12-24 on Windows; replace the address with your own.

**Claude Code** (2.1.353), as environment variables:

```bash
export ANTHROPIC_BASE_URL=http://127.0.0.1:8080
export ANTHROPIC_AUTH_TOKEN=your-heimdall-key
export ANTHROPIC_MODEL=auto
export ANTHROPIC_DEFAULT_HAIKU_MODEL=auto:save
claude
```

It says that it does not recognise the model `auto`, and works. Anthropic does not support Claude Code with other makers' models, so use [a model list](#choosing-the-models-yourself) with only Claude models if something breaks.

**Codex** (0.179.0), in `~/.codex/config.toml`, with the key in `HEIMDALL_KEY`:

```toml
model = "auto"
model_provider = "heimdall"

[model_providers.heimdall]
name = "Heimdall"
base_url = "http://127.0.0.1:8080/v1"
env_key = "HEIMDALL_KEY"
wire_api = "responses"
```

**OpenCode** (1.3.4), in `opencode.json`:

```json
{
  "model": "heimdall/auto",
  "small_model": "heimdall/auto:save",
  "provider": {
    "heimdall": {
      "npm": "@ai-sdk/openai-compatible",
      "options": { "baseURL": "http://127.0.0.1:8080/v1", "apiKey": "your-heimdall-key" },
      "models": { "auto": { "tool_call": true }, "auto:save": {} }
    }
  }
}
```

In these tests each agent changed a file, ran a check and finished, but the model was a stand-in. Only OpenCode has also worked with real models, free ones.

## How a model is chosen

Send `"model": "auto"`. Heimdall then chooses from about 330 models, using published test scores and prices:

1. **Remove** every model that breaks a hard limit: the customer's list, tools, images, prompt length, or what is left under the spending cap.
2. **Drop weak models** below a pass mark for this kind of work.
3. **Keep the ones close to the best** of what is left.
4. **Take the cheapest** of those.

If nothing reaches the pass mark, the strongest model allowed is used. A request is refused only when no allowed model can take it, and the error says why.

| Model name      | How close to the best a model must be      |
| --------------- | ------------------------------------------ |
| `auto`          | What the workspace chose, or balanced      |
| `auto:best`     | The strongest                              |
| `auto:balanced` | Close                                      |
| `auto:save`     | Further off, but still above the pass mark |

Two optional headers describe the work. `Heimdall-Task` is one of the 36 names in [`tasks.json`](src/heimdall_api/tasks.json), such as `change-codebase` or `sql-hard`. `Heimdall-Risk: high` uses the strongest model. Without a task, models are compared on overall strength.

A conversation stays on its model. It moves when that model is failing, may no longer be used, or is clearly too weak for a new task. It moves to save money only when the same task has been seen twice and the saving is large, or after an hour without use. It does not move between a tool call and its result unless its model cannot take the request or cannot be reached. If only other running requests stand in the way, by holding the rest of the budget for a moment, the reply is 429 `BUDGET_BUSY` instead of a move.

**Name your conversations if you can:** send `Heimdall-Session` with a different value for each one, subagents included. Nothing else is then needed. Without it, a conversation is recognised by its first message, the first answer to it, and the first of these that is present: `session_id` or `prompt_cache_key` in the body; the `X-Session-Id` header; `gen_ai.conversation.id` or `session.id` in the W3C `baggage` header; `metadata.user_id`. All of it is stored only as a hash. Two unnamed conversations that open with the same words at the same moment can still swap models once, on their second request.

If an `auto` model is unavailable, or says the text is too long for it, and nothing was billed, up to three others are tried in turn. A model named by the caller is never swapped.

**These are estimates.** On scores hidden from it, the ranking puts about 86% of pairs in the right order, and about 70% among the strongest models. The pass mark and the two distances are starting guesses. Prices, uptime and scores are as old as [`scorecard.json`](src/heimdall_api/scorecard.json) and do not update themselves.

### Thinking effort

A model at `low` and the same model at `max` are two different choices. Heimdall picks the model and the effort together, from `none`, `minimal`, `low`, `medium`, `high`, `xhigh` and `max`, using only levels the model accepts.

- **Cost:** each level adds its likely thinking to an answer of 1,000 tokens, up to about 5,700 more at `max`. The shares are the ones OpenRouter publishes. The total rests on one public comparison, so it is a guess until we have our own records.
- **Strength:** a model is offered from `low` up to the highest level it was tested at, and loses a little for each step below that.
- With an output limit under 8,000 tokens, long thinking is avoided, because it could use up the whole answer.
- An effort sent by the caller is always kept, and `auto` then chooses among the models that accept it.
- A thinking budget in tokens is lowered if it would not fit under the output limit of the chosen model, because makers refuse that.

### Choosing the models yourself

`GET` and `PUT /v1/workspaces/{id}/routing` read and replace a workspace's choices. Any member can read them; owners and admins can change them. The operator can use `/v1/operator/workspaces/{id}/routing`.

```json
{
  "setting": "balanced",
  "models": ["anthropic/claude-opus-5.6"],
  "blocked": [],
  "no_training": false,
  "pinned_model": null,
  "connection_mode": "any",
  "connection_targets": []
}
```

`GET /v1/catalog/tree` returns the signed-in catalog as makers → families → model leaves, for building a selection. `GET /v1/workspaces/{id}/routing/options` returns the effective tree, leaves, provider groups, connection target choices and connection policy for the workspace; `GET /v1/workspaces/{id}/keys/options` returns the same narrowed to what the workspace allows, for people who manage keys.

`GET /v1/catalog` lists every supported model for such a choice, without a key: `search`, `can` (`tools`, `images`, `files`, `free`; repeat it for several), `sort` (`newest`, `cheapest`, `name`), `offset` and `limit` (50 unless set). The reply has the `total` and the `next` offset.

Reading also returns a `version`. Send it back when saving, and the save is refused with 409 if someone else changed the choices in between.

Saving preserves every field the request omits instead of resetting it to a default: omitted `setting`, `models` (and `makers`/`families`), `blocked`, `no_training`, `pinned_model`, `connection_mode` and `connection_targets` keep their stored values. Any field that is sent replaces the stored value (`null` clears `pinned_model`; `[]` clears `connection_targets`). Because `connection_targets` must be empty when `connection_mode` is `any`, clearing targets from a stored `only` or `prefer` policy needs a compatible mode in the same request: send `connection_mode: "any"`. Sending `connection_mode: "any"` alone also clears the saved `connection_targets` automatically while preserving other omitted fields; explicit `"any"` with non-empty targets is still refused.

- **My models:** `models` is the list to choose from. Empty means any model. `makers` and `families` expand to current leaves when saved.
- **Pinned model:** `pinned_model` uses that one model for every request and never fails over to another. It wins over `models` and is reported as `model_mode: "pinned"`.
- **Never use:** `blocked` always wins. Blocking a model blocks every way it is sold.
- **Connection policy:** `connection_mode` is `any` (no preference), `prefer` (try the ordered `connection_targets` first) or `only` (use only those targets). `connection_targets` is an ordered list of `{"kind": "provider" | "provider_group", "id": "..."}`; the static `opencode` group covers OpenCode Go and OpenCode Zen. Targets never name a connection id or a model maker.
- At least two usable models must be left. The reply warns when none can read images or use tools, when one company is left, or when prices are all alike.
- The list also counts for models named by the caller and for backups. It does not count for the task reader, which is Heimdall's own tool and is chosen by whoever runs the server.

Choices are by model only. A company cannot be chosen or blocked as a whole, so a new model is used until someone blocks it. Which company's computers a model runs on is not something a workspace chooses, with one exception:

- **Never train on our data:** `no_training` is off until a workspace turns it on, on its page or here. While it is on, OpenRouter uses only hosts that do not store prompts or train on them to answer requests. It does not cover the task reader, which is Heimdall's own tool. Few free models have such a host. A named model without one is refused with `NO_PRIVATE_HOST`; `auto` goes on to another.

### Recognising the task

Off unless `HEIMDALL_TASK_READER` names a decision model on OpenRouter, with its input price in `HEIMDALL_TASK_READER_USD_PER_MILLION`. It then reads the user's latest message, with the latest few before it and the task the conversation had until now for context, up to 6,000 characters in all, and answers four questions in one call: does new work start here, does it use what was just made, does the user say the last result is wrong, and what kind of work is it? A few fixed examples go with the first question. The conversation keeps its task unless new work starts. The receipt shows `new_task`, `task_before` and `uses_earlier_work`; the last is only recorded. Tool output is left out. A model that charges a fee for each request is refused. **Each reading is a paid call**, held and charged to the workspace like any other, and it sends those words to one more company; whether that company stores them depends on the model you choose here. It is skipped for tool results and when the caller names a task. If it is slow, unsure or broken, routing goes on without it.

Each workspace can keep the server's setting (the default), turn reading off, or choose a model listed in `HEIMDALL_TASK_READER_CHOICES` (`model=price` pairs split by commas), on the Settings page or with `PUT /v1/workspaces/{id}/routing/reader`; owners and admins may change it. If the server later drops a chosen model, that workspace's tasks are not read until it chooses again. A request's record holds `reader_choice` when the workspace chose. A server older than this setting reads with its own model, so finish a rolling upgrade before relying on `off`.

## Judging finished answers

Off on every server and in every workspace until turned on. A decision model judges a sample of finished `auto` answers, in shadow only: verdicts appear in the evidence report and change no pick. The server needs all of `HEIMDALL_JUDGE=on`, `HEIMDALL_JUDGE_MODEL`, `HEIMDALL_JUDGE_USD_PER_MILLION`, `HEIMDALL_JUDGE_HOST` (the one host slug that may receive text), `HEIMDALL_JUDGE_WORKSPACE_USD` and `HEIMDALL_JUDGE_SERVER_USD` (budgets for each calendar month); otherwise nothing is judged. `HEIMDALL_JUDGE_PROVIDER_NAME` is what a reply from that host calls itself, if not the slug; a reply from another stops the judge until restart. `HEIMDALL_JUDGE_SAMPLE` is 0.05 and `HEIMDALL_JUDGE_CAP` 10 (per key and conversation, per kind and model, per month). `HEIMDALL_JUDGE=off` and a restart stops all new calls. An owner or admin turns it on for a workspace on the Settings page or with `PUT /v1/workspaces/{id}/routing/judge`; turn it on only once every server is updated. Text is held in memory only. The secret filter removes what looks like a key, sends nothing where the text speaks of a password, secret, cookie or login, and will still miss some. A reply that names a model other than the configured one, dated or not, is discarded. No judge version has been checked against people's ratings yet.

## The log and receipts

`GET /v1/requests` lists requests, newest first: which key, which model, why, how it ended, tokens and cost. Filter with `key`, `state`, `model`, `since`, `before` and `limit`. People see the same log on the workspace's page. It never holds what was asked or answered. Requests refused before a model was chosen are not in it. A key sees only its own requests unless its access is `read` or `full`.

`GET /v1/requests/{id}` shows the models considered, why any were left out, the reason for the choice, the expected and real cost, and token counts. The id is in the `Heimdall-Request-Id` reply header. Calls refused before a model is contacted have no receipt. If the caller sends a W3C `traceparent`, an OpenTelemetry `gen_ai.agent.name` or a `User-Agent`, the receipt shows the trace, agent and client. They are only labels and never change the choice.

The receipt also says how the request turned out, as `result` and `source`: `worked` or `failed` when somebody reported it, and otherwise what the next request showed, with source `observed`. That is `redone` (the user said it was wrong), `trouble`, `no_trouble_seen`, or `unknown` when nothing followed. No agent has to help. `signs` names what was seen:

| Sign               | Meaning                                                                | Counts as trouble |
| ------------------ | ---------------------------------------------------------------------- | ----------------- |
| `stuck`            | The same error a third time, with something else tried in between      | Yes               |
| `repeating`        | The same call with the same result four times running, unless waiting  | Yes               |
| `bad_call`         | A tool call that cannot be read, or a tool that does not exist         | Yes               |
| `cut_off`, `empty` | The answer stopped at a limit of 1,000 tokens or more, or said nothing | Yes               |
| `complaint`        | The user says it is wrong. Needs the task reader                       | As `redone`       |
| `error_came_back`  | The same error a second time, which is common in good work             | No                |
| `outside_trouble`  | A dead service, a missing file or a refused permission                 | No                |

`no_trouble_seen` is never counted as success. Nothing changes model because of a sign yet. Requests that name a model are not followed.

`GET /v1/requests/{id}/tasks` shows the log of that request's conversation: each piece of work in order, its kind, whether it was the `first`, the `next` step on what was just made or `unrelated`, how many messages it took, which models did it, what they cost and how it was reported to go. Kinds only, never what was said. Requests that name a model are not in it.

`POST /v1/requests/{id}/outcome` records how it went: `{"source": "tests", "result": "success"}`. Sources are `tests`, `user` and `judge`. Later learning depends on these reports.

`GET /v1/usage/history` adds up spending, requests and tokens over time. `period` is `day`, `week`, `month` or `year`, and `by` is `model`, `key` or `task`. A `call` key sees only its own; the others may add `key=`. Costs add up to what counts against the cap, so an unknown cost counts as its whole hold, and `task-reader` is what recognising tasks cost. People can also split it by person, meaning whoever made the key.

`GET /v1/workspaces/{id}/evidence` is for people; every member may read it. For each kind of work, model and effort over a `week`, `month` (the default) or `quarter`, it shows the pass rate callers reported (`tests`, else `user`; never `judge`) with its 95% interval, trouble and complaint signs, what is unknown, and the cost per success beside the best model. Under 30 counted reports there is no rate. One key or conversation counts at most 10 times per row, kinds a caller named are listed apart, and only the newest 20,000 requests are read. At most 100 rows of caller-named kinds are shown. A server works out at most two reports at once, one per workspace, and answers others with 429. It is observation, not a comparison, and changes no pick.

## Who can do what

**Programs** use an API key. It belongs to one workspace, is shown once, and only a hash is stored. It can never manage people or keys. A key starts with `hdk_` and ends with a check, so a mistyped one is refused without looking it up. Each key has its own limits:

| Setting               | Choices                                                                               | Unless set          |
| --------------------- | ------------------------------------------------------------------------------------- | ------------------- |
| `access`              | `call` models, `read` the log, or `full` for both                                     | `call`              |
| `models`              | Models it may use, on top of the workspace's own list                                 | All the workspace's |
| `connection_targets`  | Providers or provider groups the key may use; narrows only, never prefers or reorders | All the workspace's |
| `limit_usd`           | The most it may spend, held before each call like the workspace's cap                 | None                |
| `limit_period`        | The limit starts again every `day`, `week` (Monday) or `month`, in UTC                | Never               |
| `requests_per_minute` | On top of the workspace's limit                                                       | None                |
| `expires_in_days`     | 1 to 365, or `null` for never                                                         | 90                  |

A key can be paused, revoked, or replaced. Replacing gives a new secret with the same limits, spending and log, and the old secret can keep working for some hours. Its `access` is fixed when it is made. Every change is kept in the key's history. Keys made before this have `full` access. A key's connection policy is returned as `connection_targets` and `connection_mode` (`only` when it narrows to those targets, `inherit` otherwise). There is no limit by internet address yet.

**People** sign in with Google and manage keys and people on the web app's `/workspaces` page. There is no password login. An account is made only for someone invited, once Google confirms they control the address. To let anyone sign up, set `HEIMDALL_SIGN_UP_CAP_USD`: a new person then gets a workspace of their own with that spending cap, at most 100 new people a day for the whole server. The operator pays for what they use. Google confirms that only for Gmail and Google Workspace addresses, so others are refused. A sign-in lasts 12 hours, or ends after 2 hours without use. Signing in again ends the one that browser had.

| Role        | Can                                                        |
| ----------- | ---------------------------------------------------------- |
| `viewer`    | See the workspace, its spending and its members            |
| `developer` | Also create keys, and manage their own                     |
| `admin`     | Also manage every key, and people except owners            |
| `owner`     | Everything in the workspace. There is always at least one. |

**The operator** pays the provider, so only the operator can create workspaces, set caps and limits, or suspend a workspace. This uses `HEIMDALL_OPERATOR_KEY` at `/v1/operator/workspaces`. Without that setting the routes do not exist.

| Path                                                                            | Use                                                                                                         |
| ------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| `GET /auth/options`                                                             | Whether sign-in and sign-up are on                                                                          |
| `GET /auth/me`                                                                  | Who is signed in, and their workspaces                                                                      |
| `POST /auth/sign-out`                                                           | Add `?everywhere=true` to end every sign-in                                                                 |
| `GET /v1/workspaces/{id}`                                                       | Cap, spending and limits. `PATCH` renames it                                                                |
| `GET`, `POST /v1/workspaces/{id}/keys`                                          | List and create keys                                                                                        |
| `PATCH`, `DELETE …/keys/{key}`, `POST …/keys/{key}/replace`                     | Change or pause, revoke, or replace a key                                                                   |
| `GET /v1/workspaces/{id}/key-events`                                            | Every change to a key. Owners and admins                                                                    |
| `GET /v1/workspaces/{id}/requests`, `…/requests/{request}`                      | The log, and one request                                                                                    |
| `GET /v1/workspaces/{id}/requests/models`                                       | Models in the latest 5,000 requests                                                                         |
| `GET /v1/workspaces/{id}/requests/csv`                                          | The latest 10,000 requests as a file                                                                        |
| `GET /v1/workspaces/{id}/usage`                                                 | Usage over time, for everyone in it                                                                         |
| `GET`, `POST /v1/workspaces/{id}/connections`, `PATCH`, `DELETE …/{connection}` | Connected provider accounts. Owners and admins change them. The list includes `provider_groups`             |
| `PUT /v1/workspaces/{id}/connections/order`                                     | Reorder all workspace connections with `{"connection_ids": [...]}`. Owners and admins only                  |
| `PUT /v1/workspaces/{id}/connections/{connection}/models-off`                   | Turn a model off, or on, for one connection. Owners and admins only                                         |
| `GET /v1/workspaces/{id}/connections/usage`                                     | Plan usage and renewal for each connection                                                                  |
| `POST /v1/workspaces/{id}/connections/{connection}/try-now`                     | Owners and admins: make a limited unknown-renewal connection due now without clearing its limit or attempts |
| `POST /v1/workspaces/{id}/delete`                                               | Owners only. `typed` must be its name                                                                       |
| `POST /auth/delete-account`                                                     | `typed` must be the person's address                                                                        |
| `GET /v1/workspaces/{id}/members`, `PATCH`, `DELETE …/{member}`                 | List, change and remove people                                                                              |
| `POST /v1/workspaces/{id}/invitations`, `DELETE …/{email}`                      | Invite, by email if set up, or cancel                                                                       |
| `GET`, `PUT /v1/workspaces/{id}/routing`                                        | Read or partially update the model and connection choices                                                   |
| `GET /v1/workspaces/{id}/routing/options`                                       | Model tree, policy options, provider groups and connection targets                                          |
| `GET /v1/workspaces/{id}/keys/options`                                          | Key model and connection options narrowed to the workspace                                                  |
| `GET /v1/catalog/tree`                                                          | Signed-in catalog tree of makers, families and model leaves                                                 |
| `GET`, `POST /v1/operator/workspaces`, `PATCH …/{id}`                           | Operator only                                                                                               |

`POST /v1/workspaces/{id}/connections/{connection}/try-now` lets an owner or admin probe a connection whose limit has an unknown renewal now. It does not clear the limit or its attempt count. A connection that is not limited, including one whose stored renewal time has passed, answers 409 `NOT_LIMITED`; one with a known future renewal answers 409 `KNOWN_RESET_TIME`.

`PUT /v1/workspaces/{id}/connections/order` takes `{"connection_ids": [...]}` containing every connection id in the workspace exactly once, in the new order, and returns `{"connections": [...]}`. It is owner/admin only. Malformed bodies, repeated ids and missing connections answer `400 INVALID_REQUEST`; unknown or other-workspace ids answer `404 NOT_FOUND`; a refused request changes no order.

`PUT /v1/workspaces/{id}/connections/{connection}/models-off` takes `{"model": "...", "off": true}` (`false` turns it back on) and returns the connection, whose `models_off` lists what is off. That connection is then never used for that model, including as a fallback, for a sticky conversation or when named by header. Other connections still serve it; with none left, `auto` skips it and naming it answers `503 NO_SUITABLE_CONNECTION`. An unknown model answers `404 MODEL_NOT_FOUND`. See `docs/connection-routing.md`.

Suspending a workspace stops its keys at once. A stream that is already running still finishes. Removing a person ends their access and revokes every key they created, at once. The reply names those keys, so replace any that programs rely on first. Changing someone's role does not revoke their keys.

Deleting cannot be undone. A deleted workspace is out of reach at once and its keys stop; its rows are erased about five minutes later, or up to 25 hours later if the real cost of a call is still being asked for. The workspace made from this server's own settings cannot be deleted. An account cannot be deleted while it is the only owner of a workspace. Someone who signed up gets a workspace that way at most once in 30 days, so deleting everything does not give a new amount to spend.

Invitations are emailed when a mail service is set up, at most 50 a day for each workspace. If no email went out, the reply says so and the inviter passes on the link.

Each workspace has two limits: model requests per clock minute, and calls running at once. Beyond either, the reply is 429 with `Retry-After`.

## How spending works

1. Work out the most a call could cost.
2. Hold that amount in the database. If it would pass the cap, refuse the call.
3. Send the call, then replace the hold with the real cost.

A call that was never sent, or that the provider says never started, costs nothing. If the real cost is unknown (a crash, a timeout, no cost in the reply), the whole hold counts as spent. Heimdall then asks the provider connection that served the call (or OpenRouter for the server's own account) for the real cost for up to 24 hours and corrects it. If the database cannot be reached, nothing is sent. The cap is a running total, not monthly.

A provider billing more than the hold is the one way past the cap. Each OpenRouter call tells it the highest price it may use, and any excess is recorded and logged.

## Settings

| Variable                | Meaning                                       |
| ----------------------- | --------------------------------------------- |
| `HEIMDALL_DATABASE_URL` | PostgreSQL address. Unset, `DATABASE_URL`     |
| `HEIMDALL_API_KEY`      | Key callers must send, at least 24 characters |
| `HEIMDALL_WORKSPACE_ID` | Name the spending is recorded under           |
| `HEIMDALL_CAP_USD`      | Total spending cap                            |
| `OPENROUTER_API_KEY`    | Provider key                                  |

Optional, for people and limits:

| Variable                                                                      | Meaning                                                                                                                                                              |
| ----------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `HEIMDALL_GOOGLE_CLIENT_ID`, `HEIMDALL_GOOGLE_CLIENT_SECRET`                  | From a Google Cloud OAuth web client. Its redirect address is the public URL plus `/auth/callback`                                                                   |
| `HEIMDALL_PUBLIC_URL`                                                         | The web app's address, such as `https://app.example.com`. It passes `/auth` on to this server                                                                        |
| `HEIMDALL_SIGN_UP_CAP_USD`                                                    | Lets anyone with a Google address sign up, with this spending cap. Unset, people need an invitation                                                                  |
| `HEIMDALL_OPERATOR_KEY`                                                       | At least 24 characters, and not the API key                                                                                                                          |
| `HEIMDALL_REQUESTS_PER_MINUTE`                                                | 600 unless set                                                                                                                                                       |
| `HEIMDALL_CONCURRENT_REQUESTS`                                                | 50 unless set                                                                                                                                                        |
| `HEIMDALL_WORKERS`                                                            | Whole number from 1 to 64. 1 unless set; more starts that many processes on the same port                                                                            |
| `HEIMDALL_OFFER_INTERVAL_S`                                                   | Background offer and plan usage refresh interval in seconds. 3600 unless set; 0 turns both off (otherwise 60 to 86400)                                               |
| `HEIMDALL_WORKSPACE_LISTS`                                                    | Hourly read of each connected account's model list with its own key. 1 unless set; 0 turns it off (also off when offer refresh is off)                               |
| `HEIMDALL_SCORES_URL`                                                         | `https://` address of a shared score file, read once a day and applied without a restart. No default: unset, it is off. A broken or suspicious file changes nothing  |
| `HEIMDALL_SCORES_FILE`                                                        | Full path where the last good score file is kept, used only with the address. `~/.cache/heimdall/scores.json` unless set                                             |
| `HEIMDALL_PLAN_BACKOFF_START_S`                                               | First wait before re-checking a plan whose renewal time is unknown. 900 (15 minutes) unless set                                                                      |
| `HEIMDALL_PLAN_BACKOFF_FACTOR`                                                | Growth multiplier for each further unknown-renewal check. 2 unless set (whole number from 1 to 100)                                                                  |
| `HEIMDALL_PLAN_BACKOFF_CAP_S`                                                 | Largest wait between unknown-renewal checks. 28800 (8 hours) unless set                                                                                              |
| `HEIMDALL_CONNECTION_SECRET`                                                  | Encrypts workspace provider keys. At least 32 characters; unset disables saving connections                                                                          |
| `HEIMDALL_OWN_KEY_SPEND`                                                      | `on` counts calls on a workspace's own keys against its own limit instead of the cap. Plan calls are never stopped, so a charging plan can pass it. `off` unless set |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) | Optional server keys for keyed model-list refresh only                                                                                                               |

To email invitations, use any SMTP service:

| Variable                                           | Meaning                                                                                             |
| -------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| `HEIMDALL_SMTP_HOST`, `HEIMDALL_SMTP_PORT`         | The service's address. The port is 587 unless set; 465 also works. The connection must be encrypted |
| `HEIMDALL_SMTP_USERNAME`, `HEIMDALL_SMTP_PASSWORD` | From the mail service                                                                               |
| `HEIMDALL_MAIL_FROM`                               | The sending address, such as `invites@example.com`                                                  |

The web app finds this server through its own setting, `HEIMDALL_API_URL`, which is `http://127.0.0.1:8080` unless set. Set it both when building the web app and when running it. Set `HEIMDALL_AGENT_URL` there too, to the address agents should use, so the web app can show ready-made settings.

The workspace named in the settings takes its key, cap and limits from them at every start. Changing `HEIMDALL_API_KEY` revokes the old one for good: a server started with a replaced value refuses to start. A stored answer is replayed only to the API key that asked for it. A suspension survives a restart.

`HEIMDALL_POOL_FILE` replaces the choice from published scores with a table written by hand, in the form of `pool.json`. The evaluation lab uses it. The server will not start with one while any workspace has its own model list, because the table would ignore it.

`HEIMDALL_HOST`, `HEIMDALL_PORT`, `HEIMDALL_WORKERS`, `HEIMDALL_PROVIDER_URL`, `HEIMDALL_PROVIDER_TIMEOUT_S` and `HEIMDALL_PROVIDER_IDLE_S` are optional. The server does not read `.env` files.

The port is `HEIMDALL_PORT`, else `PORT`, else 8080. `HEIMDALL_HOST=::` listens on IPv6 and IPv4, as a private network such as Railway's may need.

`/healthz` says the process is running. `/readyz` also asks the database and answers 503 if it does not.

After 30 wrong keys in a minute from one address, further wrong keys get a delayed 429. Valid keys are never held back. The address is the connection's; behind a proxy, all callers share one count unless uvicorn's `FORWARDED_ALLOW_IPS` names the proxy.

With `HEIMDALL_WORKERS` above 1, each worker process runs its own copy of the server on the same port, so every processor core can be used. Each process opens up to 10 database connections. Each process also keeps its own memory of recent work, such as which models are resting after a refusal, the short connection cooldown, and the first-failure plan-refresh backoff before a snapshot row exists; persisted plan snapshots still use database CAS. Each runs the bookkeeping loop.

Without a limit from the caller, a reply may use up to 32,000 tokens.

`HEIMDALL_DATABASE_URL` needs characters such as `/ # ? @` in its password written in their %-encoded form. `HEIMDALL_PROVIDER_URL` must be `https://` unless it is this computer.

## Check it

`TEST_DATABASE_URL` must point to a PostgreSQL server where databases can be created. The tests never call a real provider.

```powershell
uv run pytest -m "not container"
```

The `container` tests run code in a locked-down container, so they need Docker. GitHub runs them with all the others.

## The evaluation lab

`lab` measures whether choosing a model for each request beats always using one good model. It is not part of the server or its image.

```powershell
uv run python -m lab replay
```

- `replay` runs the gateway's own routing code on [recorded public results](lab/embedllm.md). It compares the router with the best single model, the cheapest model, a task table and its own choices shuffled. Models are chosen on one set of questions and scored on another. It says "routing wins" only if the 95% ranges show it is cheaper for each success and at most 2 points less successful.
- `tasks` checks eight small coding tasks against a right and a wrong answer, in the container. The container has no network, no writable disk and little memory. It never receives the expected answers, so code cannot pass by reading them or by printing "passed".
- `fetch` downloads the recorded results again, about 555 MB, and keeps only which model was right.
- `compare` scores hosted decision models on their saved answers and writes [the comparison](lab/decisions.md). Each subject is hidden in turn, to test work the rules were not learned from. The best model is picked on one set of questions and judged on another, with its fee counted. Two controls, "kind always right" and "kind at random", show whether the data can tell a good decision model from a bad one.
- `ask` puts the 5,164 public questions to a decision model. **It spends money**, never more than the limit you give, and needs `OPENROUTER_API_KEY`. Answers are saved as they arrive, so a stopped run continues where it left off. Question text is fetched once (20 MB), checked, and never committed.

```powershell
uv run python -m lab ask perplexity/pplx-decider-v1.2 0.50
```

- `which` says which models suit a kind of work, and why, from public tests. Without a name it lists the 36 tasks. It shows every model's place, what the place is based on, the most the request could cost, and why models were ruled out. It also shows what each setting would pick. Live requests use the same rule.
- `check-ranking` hides real scores, ranks without them, and shows how far off the ranking was.

```powershell
uv run python -m lab which sql-hard
```

To refresh the scorecard, `src/heimdall_api/scorecard.json`, which holds the facts and published scores of every model OpenRouter lists (free, but it needs `OPENROUTER_API_KEY`):

```bash
uv run python -m lab scorecard
```

It also adds the text-to-SQL and academic-research scores in `lab/published.json`, copied from public leaderboards and papers, each credited there. That file is not refreshed automatically.

The decision models are listed in [`lab/ask.py`](lab/ask.py); adding another is one line. Jev is left out until TypeSafe gives written permission.

## Not built yet

The task reader has met real decision models only in a small test on 2026-12-24, so how well it names tasks is not known yet. Before customers use it, it needs secrets removed from the text.

`anthropic-beta` headers are not passed on. Uninvited sign-up is not offered. Web pages for the operator are part of step 9. Answers are stored for 24 hours only when the caller sends an `Idempotency-Key`.
