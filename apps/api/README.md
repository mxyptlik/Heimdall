# Heimdall API

The Python gateway. Plan: [architecture v2](../../docs/architecture-v2.md). **Steps 1 to 4 of 9 are built:** a hard spending cap, safe retries, live streaming, cancelling, tool calls, routing by fixed rules with a receipt for each call, and access: workspaces, keys, Google sign-in and request limits. No decision model is connected yet: the caller says what kind of task it is.

## Formats

| Path                   | Works with               |
| ---------------------- | ------------------------ |
| `/v1/chat/completions` | OpenAI Chat clients      |
| `/v1/messages`         | Anthropic clients        |
| `/v1/responses`        | OpenAI Responses clients |

Requests and replies pass through unchanged, so tool-call ids and thinking blocks survive. A field that could make a call cost more than its hold (web search, priority speed, extra models, images for now) is refused by name.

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

A conversation stays on its model. It can move only when its task or risk changes, the model is unavailable or cannot take the request, or it has been idle for an hour. It does not move between a tool call and its result unless the model cannot take the request. Conversations are recognised by their first message plus `session_id`, `prompt_cache_key`, `metadata.user_id` or the `Heimdall-Session` header, stored only as a hash. Send one of these if separate conversations may open with the same words.

If an `auto` model is unavailable and nothing was billed, one backup is tried.

**The lists in `pool.json` are estimates, not measurements.** Step 5 replaces them with test results. Prices were read from the OpenRouter catalog on 2026-12-22 and do not update themselves.

## Receipts

`GET /v1/requests/{id}` shows the models considered, why any were left out, the reason for the choice, the expected and real cost, and token counts. The id is in the `Heimdall-Request-Id` reply header. Calls refused before a model is contacted have no receipt.

`POST /v1/requests/{id}/outcome` records how it went: `{"source": "tests", "result": "success"}`. Sources are `tests`, `user` and `judge`. Later learning depends on these reports.

## Who can do what

**Programs** use an API key. It belongs to one workspace, is shown once, and only a hash is stored. It can make model calls and read that workspace's usage and receipts. It cannot manage people or keys.

**People** sign in with Google at `/auth/sign-in`. There is no password login and no open registration. An account is made only for someone invited, once Google confirms they control the address. Google confirms that only for Gmail and Google Workspace addresses, so others are refused. A sign-in lasts 12 hours.

| Role        | Can                                                        |
| ----------- | ---------------------------------------------------------- |
| `viewer`    | See the workspace, its spending and its members            |
| `developer` | Also create and revoke keys                                |
| `admin`     | Also invite, change and remove people, except owners       |
| `owner`     | Everything in the workspace. There is always at least one. |

**The operator** pays the provider, so only the operator can create workspaces, set caps and limits, or suspend a workspace. This uses `HEIMDALL_OPERATOR_KEY` at `/v1/operator/workspaces`. Without that setting the routes do not exist.

| Path                                                            | Use                                                  |
| --------------------------------------------------------------- | ---------------------------------------------------- |
| `GET /auth/me`                                                  | Who is signed in, and their workspaces               |
| `POST /auth/sign-out`                                           | Add `?everywhere=true` to end every sign-in          |
| `GET /v1/workspaces/{id}`                                       | Cap, spending and limits                             |
| `GET`, `POST /v1/workspaces/{id}/keys`, `DELETE …/keys/{key}`   | List, create and revoke keys                         |
| `GET /v1/workspaces/{id}/members`, `PATCH`, `DELETE …/{member}` | List, change and remove people                       |
| `POST /v1/workspaces/{id}/invitations`, `DELETE …/{email}`      | Invite or cancel. Heimdall sends no email: tell them |
| `GET`, `POST /v1/operator/workspaces`, `PATCH …/{id}`           | Operator only                                        |

Suspending a workspace stops its keys at once. Removing a person ends their access at once, but keys they made belong to the workspace and keep working; the reply lists them so they can be revoked.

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
| `HEIMDALL_PUBLIC_URL`                                        | This server's address as people see it, such as `https://api.example.com`                          |
| `HEIMDALL_OPERATOR_KEY`                                      | At least 24 characters, and not the API key                                                        |
| `HEIMDALL_REQUESTS_PER_MINUTE`                               | 600 unless set                                                                                     |
| `HEIMDALL_CONCURRENT_REQUESTS`                               | 50 unless set                                                                                      |

The workspace named in the settings takes its key, cap and limits from them at every start. Changing `HEIMDALL_API_KEY` revokes the old one. A suspension survives a restart.

`HEIMDALL_POOL_FILE` replaces the built-in `pool.json`. `HEIMDALL_DATA_COLLECTION` is `deny` unless set to `allow`; `deny` tells OpenRouter to use only hosts that do not keep or train on prompts.

`HEIMDALL_HOST`, `HEIMDALL_PORT`, `HEIMDALL_PROVIDER_URL`, `HEIMDALL_PROVIDER_TIMEOUT_S` and `HEIMDALL_PROVIDER_IDLE_S` are optional. The server does not read `.env` files.

Without a limit from the caller, a reply may use up to 32,000 tokens.

## Check it

`TEST_DATABASE_URL` must point to a PostgreSQL server where databases can be created. The tests never call a real provider.

```powershell
uv run pytest
```

## Not built yet

Images and files are refused, not ignored. `anthropic-beta` headers are not passed on. Uninvited sign-up, emailed invitations and web pages for all this are not built; the console is step 9. Answers are stored for 24 hours only when the caller sends an `Idempotency-Key`.
