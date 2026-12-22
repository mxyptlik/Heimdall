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
