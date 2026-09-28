---
title: Python quickstart
description: Make a first authorized request with the Heimdall Python SDK, and read the result, interruption and cost correctly.
slug: guides/quickstart-python
tags:
  - guide
  - python
version: v1
updated: 2026-09-27
order: 20
---

# Python quickstart

Call Heimdall from your server and handle both a complete answer and an interrupted response.
You need an application-scoped Heimdall key, a published policy and a live-ready provider connection.

## Install from source

The SDK is not yet published to PyPI. From the repository root:

```bash
python -m pip install ./sdk/python
```

Set HEIMDALL_BASE_URL, HEIMDALL_API_KEY and HEIMDALL_POLICY_REF in your server environment.
Use the actual policy reference from your workspace. Never commit credentials or put them in a browser bundle.

## Make a request

The Python result has an ok flag. Success exposes value; failure exposes code, message,
retryable, certainty and status directly. It has no nested error member.
Generate one idempotency key for new work and keep that same key when recovering the same request.

```python
import os
import uuid

from heimdall_sdk import HeimdallClient

client = HeimdallClient(
    base_url=os.environ["HEIMDALL_BASE_URL"],
    api_key=os.environ["HEIMDALL_API_KEY"],
)
response = client.invoke(
    {
        "applicationProfile": "coding-agent",
        "policyRef": os.environ["HEIMDALL_POLICY_REF"],
        "messages": [
            {"role": "user", "content": [{"type": "text", "text": "Explain this stack trace."}]}
        ],
    },
    idempotency_key=str(uuid.uuid4()),
)
if not response.ok:
    raise RuntimeError(f"{response.code}: {response.message}")

result = response.value
print(result["status"], result["candidateId"])
for event in result["events"]:
    if event["kind"] == "text":
        print(event.get("delta", ""), end="")
if result["status"] != "completed":
    print("\nThe response was interrupted. Check request activity before retrying.")
elif not any(event.get("kind") == "finish" and event.get("reason") == "completed" for event in result["events"]):
    print("\nThe output is incomplete or truncated. Inspect the finish reason before continuing.")
```

The selected model and its delivered events belong to the invocation result. An interrupted response
is not a completed answer. Check the activity record before deciding to make another paid call.

## Async

The async client is a thread-backed facade over the synchronous client. Instantiate it directly;
it does not implement an async context manager.

```python
import asyncio
import os
import uuid

from heimdall_sdk import AsyncHeimdallClient


async def main() -> None:
    client = AsyncHeimdallClient(
        base_url=os.environ["HEIMDALL_BASE_URL"],
        api_key=os.environ["HEIMDALL_API_KEY"],
    )
    response = await client.invoke(
        {
            "applicationProfile": "chat",
            "policyRef": os.environ["HEIMDALL_POLICY_REF"],
            "messages": [
                {"role": "user", "content": [{"type": "text", "text": "Summarise this ticket."}]}
            ],
        },
        idempotency_key=str(uuid.uuid4()),
    )
    if not response.ok:
        raise RuntimeError(f"{response.code}: {response.message}")
    result = response.value
    print(result["status"], result["candidateId"])
    for event in result["events"]:
        if event["kind"] == "text":
            print(event.get("delta", ""), end="")
    if result["status"] != "completed":
        print("\nThe response was interrupted. Check request activity before retrying.")
    elif not any(event.get("kind") == "finish" and event.get("reason") == "completed" for event in result["events"]):
        print("\nThe output is incomplete or truncated. Inspect the finish reason before continuing.")


asyncio.run(main())
```

## Stream and cancel

Use stream=True to receive events incrementally. This complete example intentionally stops after
the first text fragment; your application can instead stop when its own user cancels.

```python
import os
from heimdall_sdk import HeimdallClient

client = HeimdallClient(base_url=os.environ["HEIMDALL_BASE_URL"], api_key=os.environ["HEIMDALL_API_KEY"])
stream = client.invoke({
    "applicationProfile": "chat",
    "policyRef": os.environ["HEIMDALL_POLICY_REF"],
    "messages": [{"role": "user", "content": [{"type": "text", "text": "Explain caching."}]}],
}, stream=True)
for chunk in stream:
    if chunk.event.get("kind") == "text":
        print(chunk.event.get("delta", ""), end="")
        stream.cancel()
        break
```

Cancellation keeps the delivered prefix. A stream without a successful finish remains incomplete.
See [streaming and retry safety](/docs/concepts/idempotency-and-streaming).

## Next steps

Use [recipes](/docs/guides/recipes) for coding agents, chat and RAG. If a call fails,
read its code and certainty before retrying; the [error reference](/docs/reference/errors) explains recovery.
