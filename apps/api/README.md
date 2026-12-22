# Heimdall API

The Python gateway. Plan: [architecture v2](../../docs/architecture-v2.md). **Step 1 of 9 is built:** the server, one ledger, a hard spending cap and safe retries. It does not route yet: the caller names the model.

## How spending works

1. Work out the most a call could cost.
2. Hold that amount in the database. If it would pass the cap, refuse the call.
3. Send the call, then replace the hold with the real cost.

If the real cost is unknown (a crash, a timeout, no cost in the reply), the whole hold counts as spent. If the database cannot be reached, nothing is sent. The cap is a running total, not monthly.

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

`HEIMDALL_HOST`, `HEIMDALL_PORT`, `HEIMDALL_PROVIDER_URL` and `HEIMDALL_PROVIDER_TIMEOUT_S` are optional. The server does not read `.env` files.

Each entry under `models` needs `id`, `input_usd_per_million`, `output_usd_per_million`, `context_tokens` and `max_output_tokens`.

## Check it

`TEST_DATABASE_URL` must point to a PostgreSQL server where databases can be created. The tests never call a real provider.

```powershell
uv run pytest
```

## Not built yet

Streaming, tools and images are refused, not ignored. One key serves one workspace until step 4. Answers are stored for 24 hours only when the caller sends an `Idempotency-Key`.
