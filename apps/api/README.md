# Heimdall API

The Python gateway. Plan: [architecture v2](../../docs/architecture-v2.md). **Steps 1 to 4 of 9 are built:** a hard spending cap, safe retries, live streaming, cancelling, tool calls, routing by fixed rules with a receipt for each call, and access: workspaces, keys, Google sign-in and request limits. No decision model is connected yet: the caller says what kind of task it is.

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

## How a model is chosen

Send `"model": "auto"`. Two optional headers describe the work:

| Header          | Meaning                                                               |
| --------------- | --------------------------------------------------------------------- |
| `Heimdall-Task` | `classify`, `extract`, `summarise`, `document`, `explain`, or another |
| `Heimdall-Risk` | `normal` (default) or `high`                                          |

1. **High risk** uses only the high-risk list, at any prompt length.
2. **A known task** uses the cheapest model listed as good enough for it.
3. **Anything else**, including no task at all, uses the safe default.

Models that cannot take the request (no tools, prompt too long) are left out. If none can, the call is refused. A model named by the caller is never swapped.

A conversation stays on its model. It can move only when its task or risk changes, the model is unavailable or cannot take the request, or it has been idle for an hour. It does not move between a tool call and its result unless the model cannot take the request. Conversations are recognised by their first message plus the first of these that is present, stored only as a hash: `session_id` or `prompt_cache_key` in the body; the `Heimdall-Session` or `X-Session-Id` header; `gen_ai.conversation.id` or `session.id` in the W3C `baggage` header; `metadata.user_id`. Send one of these if separate conversations may open with the same words.

If an `auto` model is unavailable and nothing was billed, one backup is tried.

**The lists in `pool.json` are estimates, not measurements.** Measuring them needs paid model calls, which are part of step 7. Prices were read from the OpenRouter catalog on 2026-12-22 and do not update themselves.

## Receipts

`GET /v1/requests/{id}` shows the models considered, why any were left out, the reason for the choice, the expected and real cost, and token counts. The id is in the `Heimdall-Request-Id` reply header. Calls refused before a model is contacted have no receipt. If the caller sends a W3C `traceparent`, an OpenTelemetry `gen_ai.agent.name` or a `User-Agent`, the receipt shows the trace, agent and client. They are only labels and never change the choice.

`POST /v1/requests/{id}/outcome` records how it went: `{"source": "tests", "result": "success"}`. Sources are `tests`, `user` and `judge`. Later learning depends on these reports.

## Who can do what

**Programs** use an API key. It belongs to one workspace, is shown once, and only a hash is stored. It can make model calls and read that workspace's usage and receipts. It cannot manage people or keys.

**People** sign in with Google and manage keys and people on the web app's `/workspaces` page. There is no password login and no open registration. An account is made only for someone invited, once Google confirms they control the address. Google confirms that only for Gmail and Google Workspace addresses, so others are refused. A sign-in lasts 12 hours.

| Role        | Can                                                        |
| ----------- | ---------------------------------------------------------- |
| `viewer`    | See the workspace, its spending and its members            |
| `developer` | Also create and revoke keys                                |
| `admin`     | Also invite, change and remove people, except owners       |
| `owner`     | Everything in the workspace. There is always at least one. |

**The operator** pays the provider, so only the operator can create workspaces, set caps and limits, or suspend a workspace. This uses `HEIMDALL_OPERATOR_KEY` at `/v1/operator/workspaces`. Without that setting the routes do not exist.

| Path                                                            | Use                                         |
| --------------------------------------------------------------- | ------------------------------------------- |
| `GET /auth/me`                                                  | Who is signed in, and their workspaces      |
| `POST /auth/sign-out`                                           | Add `?everywhere=true` to end every sign-in |
| `GET /v1/workspaces/{id}`                                       | Cap, spending and limits                    |
| `GET`, `POST /v1/workspaces/{id}/keys`, `DELETE …/keys/{key}`   | List, create and revoke keys                |
| `GET /v1/workspaces/{id}/members`, `PATCH`, `DELETE …/{member}` | List, change and remove people              |
| `POST /v1/workspaces/{id}/invitations`, `DELETE …/{email}`      | Invite, by email if set up, or cancel       |
| `GET`, `POST /v1/operator/workspaces`, `PATCH …/{id}`           | Operator only                               |

Suspending a workspace stops its keys at once. Removing a person ends their access and revokes every key they created, at once. The reply names those keys, so replace any that programs rely on first. Changing someone's role does not revoke their keys.

Invitations are emailed when a mail service is set up, at most 50 a day for each workspace. If no email went out, the reply says so and the inviter passes on the link.

Each workspace has two limits: model requests per clock minute, and calls running at once. Beyond either, the reply is 429 with `Retry-After`.

## How spending works

1. Work out the most a call could cost.
2. Hold that amount in the database. If it would pass the cap, refuse the call.
3. Send the call, then replace the hold with the real cost.

If the real cost is unknown (a crash, a timeout, no cost in the reply), the whole hold counts as spent. Heimdall then asks OpenRouter for the real cost for up to 24 hours and corrects it. If the database cannot be reached, nothing is sent. The cap is a running total, not monthly.

A provider billing more than the hold is the one way past the cap. Each call tells OpenRouter the highest price it may use, and any excess is recorded and logged.

## Settings

| Variable                | Meaning                                       |
| ----------------------- | --------------------------------------------- |
| `HEIMDALL_DATABASE_URL` | PostgreSQL address                            |
| `HEIMDALL_API_KEY`      | Key callers must send, at least 24 characters |
| `HEIMDALL_WORKSPACE_ID` | Name the spending is recorded under           |
| `HEIMDALL_CAP_USD`      | Total spending cap                            |
| `OPENROUTER_API_KEY`    | Provider key                                  |

Optional, for people and limits:

| Variable                                                     | Meaning                                                                                            |
| ------------------------------------------------------------ | -------------------------------------------------------------------------------------------------- |
| `HEIMDALL_GOOGLE_CLIENT_ID`, `HEIMDALL_GOOGLE_CLIENT_SECRET` | From a Google Cloud OAuth web client. Its redirect address is the public URL plus `/auth/callback` |
| `HEIMDALL_PUBLIC_URL`                                        | The web app's address, such as `https://app.example.com`. It passes `/auth` on to this server      |
| `HEIMDALL_OPERATOR_KEY`                                      | At least 24 characters, and not the API key                                                        |
| `HEIMDALL_REQUESTS_PER_MINUTE`                               | 600 unless set                                                                                     |
| `HEIMDALL_CONCURRENT_REQUESTS`                               | 50 unless set                                                                                      |

To email invitations, use any SMTP service:

| Variable                                           | Meaning                                                                                             |
| -------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| `HEIMDALL_SMTP_HOST`, `HEIMDALL_SMTP_PORT`         | The service's address. The port is 587 unless set; 465 also works. The connection must be encrypted |
| `HEIMDALL_SMTP_USERNAME`, `HEIMDALL_SMTP_PASSWORD` | From the mail service                                                                               |
| `HEIMDALL_MAIL_FROM`                               | The sending address, such as `invites@example.com`                                                  |

The web app finds this server through its own setting, `HEIMDALL_API_URL`, which is `http://127.0.0.1:8080` unless set. Set it both when building the web app and when running it.

The workspace named in the settings takes its key, cap and limits from them at every start. Changing `HEIMDALL_API_KEY` revokes the old one. A suspension survives a restart.

`HEIMDALL_POOL_FILE` replaces the built-in `pool.json`. `HEIMDALL_DATA_COLLECTION` is `deny` unless set to `allow`; `deny` tells OpenRouter to use only hosts that do not keep or train on prompts.

`HEIMDALL_HOST`, `HEIMDALL_PORT`, `HEIMDALL_PROVIDER_URL`, `HEIMDALL_PROVIDER_TIMEOUT_S` and `HEIMDALL_PROVIDER_IDLE_S` are optional. The server does not read `.env` files.

Without a limit from the caller, a reply may use up to 32,000 tokens.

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

- `which` says which models suit a kind of work, and why, from public tests. Without a name it lists the 36 tasks. It shows every model's place, what the place is based on, the most the request could cost, and why models were ruled out. It does not pick the best value: that rule is not decided. Live requests do not use it yet.
- `check-ranking` hides real scores, ranks without them, and shows how far off the ranking was.

```powershell
uv run python -m lab which sql-hard
```

To refresh the scorecard, `lab/scorecard.json`, which holds the facts and published scores of every model OpenRouter lists (free, but it needs `OPENROUTER_API_KEY`):

```bash
uv run python -m lab scorecard
```

It also adds the text-to-SQL and academic-research scores in `lab/published.json`, copied from public leaderboards and papers, each credited there. That file is not refreshed automatically.

The decision models are listed in [`lab/ask.py`](lab/ask.py); adding another is one line. Jev is left out until TypeSafe gives written permission.

## Not built yet

No decision model reads live requests. That waits for the comparison, and also needs secrets removed from the text, a setting to turn it off for a workspace, and its name on the receipt.

`anthropic-beta` headers are not passed on. Uninvited sign-up is not offered. Web pages for receipts, routing and the operator are part of step 9. Answers are stored for 24 hours only when the caller sends an `Idempotency-Key`.
