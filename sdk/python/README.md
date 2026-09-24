# Heimdall Python SDK (T048)

Typed Python client for the Heimdall gateway: route, invoke (JSON or SSE
streaming), tool selection, outcome feedback, model listing, and health.
Standard library only — a fresh environment installs and runs it with no
third-party dependencies.

## Install

```sh
python -m pip install ./sdk/python
```

## Quick start

```python
from heimdall_sdk import create_client

client = create_client("https://api.heimdall.example.com", api_key)  # never hard-code keys

result = client.route({
    "applicationProfile": "coding-agent",
    "policyRef": "pol_example001",
    "messages": [{"role": "user", "content": [{"type": "text", "text": "fix the login bug"}]}],
})
if result.ok:
    print(result.value["candidateId"], result.value["routingState"])
else:
    print(result.code, result.status, result.retryable)

# Streaming invocation (SSE); every event is yielded with its raw payload.
stream = client.invoke(
    {"applicationProfile": "coding-agent", "policyRef": "pol_example001", "messages": [...]},
    stream=True,
)
for chunk in stream:
    handle(chunk.event)

# Async facade (thread-backed, stdlib only)
from heimdall_sdk import create_async_client
async_client = create_async_client("https://api.heimdall.example.com", api_key)
result = await async_client.route({...})
async for chunk in await async_client.invoke({...}, stream=True):
    handle(chunk.event)
```

## Semantics shared with the TypeScript SDK

- **Explicit results.** Every call returns `SdkResult(value=...)` or
  `SdkError(code, message, retryable, certainty, status)`; errors are never
  raised for HTTP or transport failures.
- **Shared parity fixtures.** `sdk/parity/error-mapping.v1.json` and the
  contract invocation fixtures in
  `packages/contracts/test/fixtures/invocation/` are consumed by both SDK test
  suites: the same status/body cases map to the same error fields, and the
  same SSE fixtures parse to the same event sequences.
- **Error mapping.** Parseable bodies win; `retryable` derives from the HTTP
  status (>= 500); unparseable bodies fall back to `INVALID_REQUEST` with
  `HTTP <status>`; timeouts map to `DEADLINE_EXCEEDED` (504, retryable),
  cancellation to `CANCELLED` (499, non-retryable), transport failures to
  `PROVIDER_UNAVAILABLE` (502, retryable).
- **Streaming.** `data:` frames are parsed in order, malformed frames are
  skipped, `data: [DONE]` ends the stream, and a non-2xx response yields one
  error event with the mapped error.
- **Cancellation.** Pass `cancel_event=threading.Event()`; it is checked before
  the request and between stream frames (a request already in flight is
  bounded by `timeout_ms`, not aborted mid-socket). `stream.cancel()` stops
  iteration and closes the response.

## Tests

```sh
python -m unittest discover -s sdk/python/tests -v
```

The suite spins up a local HTTP server, replays every valid contract
invocation fixture as SSE, checks the shared parity cases, and covers
cancellation, deadlines, transport failures, the async facade, and the
auxiliary endpoints. It passes from a fresh virtual environment against the
installed package.
