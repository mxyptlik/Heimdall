---
title: Recipes
description: Coding-agent, chat and RAG patterns, plus retries, cancellation and outcome submission.
slug: guides/recipes
tags:
  - guide
  - python
  - patterns
version: v1
updated: 2026-09-28
order: 22
---

# Integration recipes

Heimdall owns model routing and optional tool selection. Your application owns its messages,
retrieval, agent loop and tool execution. Start from the [Python](/docs/guides/quickstart-python)
or [TypeScript](/docs/guides/quickstart-typescript) quickstart before adapting these patterns.

## Coding agents and selected tools

Supply the actual tools visible to your agent. Enabled selection requires a catalog, even when
that catalog is empty. A route decision returns selectedToolIds; an invocation result is a
different envelope and does not promise selectedToolIds on its final event.

```python
import os
from heimdall_sdk import HeimdallClient

client = HeimdallClient(base_url=os.environ["HEIMDALL_BASE_URL"], api_key=os.environ["HEIMDALL_API_KEY"])
response = client.route({
    "applicationProfile": "coding-agent",
    "policyRef": os.environ["HEIMDALL_POLICY_REF"],
    "messages": [{"role": "user", "content": [{"type": "text", "text": "Explain this repository."}]}],
    "toolSelection": {"enabled": True, "catalog": []},
})
if not response.ok:
    raise RuntimeError(f"{response.code}: {response.message}")
print(response.value["selectedToolIds"])
print(response.value["routingState"])
```

```typescript
import { createHeimdallClient } from '@heimdall/sdk';

const client = createHeimdallClient({
  baseUrl: process.env.HEIMDALL_BASE_URL!,
  apiKey: process.env.HEIMDALL_API_KEY!,
});

const response = await client.route({
  applicationProfile: 'coding-agent',
  policyRef: process.env.HEIMDALL_POLICY_REF!,
  messages: [{ role: 'user', content: [{ type: 'text', text: 'Explain this repository.' }] }],
  toolSelection: { enabled: true, catalog: [] },
});

if (!response.ok) {
  throw new Error(`${response.error.code}: ${response.error.message}`);
}
console.log(response.value.selectedToolIds);
console.log(response.value.routingState);
```

The empty catalog intentionally exposes no tools. Replace it with complete tool definitions from
your executor, following the API schema. Execute only allowed calls in your application.
Carry forward the returned routingState unchanged when continuing the same work. Do not create
a priorState.continuity field: that is not part of the canonical request.

## DeepSeek Harness

Use the repository's integrations/deepseek-harness connector and its runbook. Configure baseUrl,
apiKey and policyRef, and register routing before competing model-selection hooks.
The connector prepares the visible model and tool set before the harness records its request;
the harness remains the executor. Its supported first slice is text/native tools. Consult the
connector runbook for current driver boot commands and its explicit attachment and auxiliary-call limits.

## Chat and RAG

Choose the chat or rag application profile and omit toolSelection if tools are unnecessary.
For RAG, perform retrieval in your application, then send the assembled messages. Heimdall does not
fetch documents or run your retrieval pipeline. Your policy still constrains where the assembled
request may go and which models have sufficient context capacity.

## Existing OpenAI-compatible applications

Point an application that supports a custom server base URL at the gateway's OpenAI-compatible
endpoint and supply a Heimdall key. Configure its model/policy mapping using the gateway's
compatibility configuration. Support depends on the client's available custom-provider settings;
this does not imply a shipped connector for every application. Use the native API for routing reasons,
tool selection and caller-carried routing state.

## Retry safely

Reuse the same idempotency key for the same invocation. A key with a changed payload is a conflict.
Check retryable and certainty on an error; do not blindly resubmit an uncertain or interrupted call.
Bounded pre-content fallback is different from restarting an answer after visible output.

## Submit an outcome

Record an observation using an actual accepted label. Supply decision_id only when you have the
real decision identifier. Consent is explicit, and observations are not automatically trusted evaluations.

```python
import os
from heimdall_sdk import HeimdallClient

client = HeimdallClient(base_url=os.environ["HEIMDALL_BASE_URL"], api_key=os.environ["HEIMDALL_API_KEY"])
response = client.record_outcome(
    event_key="coding-observation-1",
    label="tests_passed",
    payload={"test_command": "project test command", "exit_code": 0},
    consent=True,
)
if not response.ok:
    raise RuntimeError(f"{response.code}: {response.message}")
```

```typescript
import { createHeimdallClient } from '@heimdall/sdk';

const client = createHeimdallClient({
  baseUrl: process.env.HEIMDALL_BASE_URL!,
  apiKey: process.env.HEIMDALL_API_KEY!,
});

const response = await client.recordOutcome({
  eventKey: 'coding-observation-1',
  label: 'tests_passed',
  payload: { test_command: 'project test command', exit_code: 0 },
  consent: true,
});

if (!response.ok) {
  throw new Error(`${response.error.code}: ${response.error.message}`);
}
```

See [activity and cost](/docs/concepts/activity-and-cost) and the
[API reference](/docs/reference) for the exact envelopes.
