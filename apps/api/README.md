# Heimdall API

The Python gateway. Plan: [architecture v2](../../docs/architecture-v2.md). **Steps 1 and 2 of 9 are built:** a hard spending cap, safe retries, live streaming, cancelling and tool calls. It does not route yet: the caller names the model.

## Formats

| Path                   | Works with               |
| ---------------------- | ------------------------ |
| `/v1/chat/completions` | OpenAI Chat clients      |
| `/v1/messages`         | Anthropic clients        |
| `/v1/responses`        | OpenAI Responses clients |

Requests and replies pass through unchanged, so tool-call ids and thinking blocks survive. A field that could make a call cost more than its hold (web search, priority speed, extra models, images for now) is refused by name.

Closing a stream stops the provider call. Closing a non-streamed call does not: it finishes and its cost is recorded. A stream the provider cuts off ends with an error event, so it never looks complete.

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
| `HEIMDALL_MODELS_FILE`  | JSON list of allowed models and prices        |
| `OPENROUTER_API_KEY`    | Provider key                                  |

`HEIMDALL_HOST`, `HEIMDALL_PORT`, `HEIMDALL_PROVIDER_URL`, `HEIMDALL_PROVIDER_TIMEOUT_S` and `HEIMDALL_PROVIDER_IDLE_S` are optional. The server does not read `.env` files.

Each entry under `models` needs `id`, `input_usd_per_million`, `output_usd_per_million`, `context_tokens` and `max_output_tokens`. Add `cache_write_usd_per_million` if writing to the cache costs more than normal input. Use the highest price tier the context allows. Without a limit from the caller, a reply may use up to 32,000 tokens.

## Check it

`TEST_DATABASE_URL` must point to a PostgreSQL server where databases can be created. The tests never call a real provider.

```powershell
uv run pytest
```

## Not built yet

Images and files are refused, not ignored. `anthropic-beta` headers are not passed on. One key serves one workspace until step 4. Answers are stored for 24 hours only when the caller sends an `Idempotency-Key`.
