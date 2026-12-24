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
