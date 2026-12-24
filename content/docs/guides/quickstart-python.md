---
title: Python quickstart
description: Send a first request with the official OpenAI client, see which model answered, and stream the reply.
slug: guides/quickstart-python
tags:
  - guide
  - python
version: v1
updated: 2026-12-24
order: 20
---

# Python quickstart

Heimdall speaks the same language as OpenAI's API, so you use the official `openai` package and point it at your Heimdall server. There is no Heimdall package to install.

## Install

```bash
pip install openai
```

Set `HEIMDALL_BASE_URL` to your server's address and `HEIMDALL_API_KEY` to a key from the **API keys** page of your workspace. Keep the key on your server, never in a browser.

## Make a request

Ask for the model `auto`, and Heimdall picks one. The reply says which model answered.

```python
import os
import uuid

from openai import OpenAI

client = OpenAI(
    base_url=os.environ["HEIMDALL_BASE_URL"] + "/v1",
    api_key=os.environ["HEIMDALL_API_KEY"],
)
reply = client.chat.completions.with_raw_response.create(
    model="auto",
    messages=[{"role": "user", "content": "Explain this stack trace."}],
    # Send the same key again only to retry this same request.
    extra_headers={"Idempotency-Key": str(uuid.uuid4())},
)
print("Answered by", reply.headers["heimdall-model"])
print(reply.parse().choices[0].message.content)
```

## Stream a response

```python
import asyncio
import os

from openai import AsyncOpenAI


async def main() -> None:
    client = AsyncOpenAI(
        base_url=os.environ["HEIMDALL_BASE_URL"] + "/v1",
        api_key=os.environ["HEIMDALL_API_KEY"],
    )
    stream = await client.chat.completions.create(
        model="auto",
        messages=[{"role": "user", "content": "Summarise this ticket."}],
        stream=True,
    )
    async for chunk in stream:
        if chunk.choices:
            print(chunk.choices[0].delta.content or "", end="", flush=True)


asyncio.run(main())
```

## Next steps

The [recipes](/docs/guides/recipes) cover coding agents, saying what kind of work a request is, and safe retries. If a call fails, see the [error reference](/docs/reference/errors).
