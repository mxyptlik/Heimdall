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
