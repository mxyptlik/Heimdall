# @heimdall/sdk

Typed TypeScript client for the Heimdall gateway: route, invoke (JSON or SSE
streaming), tool selection, outcome feedback, model listing, and health. It
depends only on `@heimdall/contracts` for types.

```ts
import { createHeimdallClient } from '@heimdall/sdk/client';

const client = createHeimdallClient({
  baseUrl: 'https://api.heimdall.example.com',
  apiKey: process.env.HEIMDALL_API_KEY!, // never hard-code keys
});

const result = await client.route({
  applicationProfile: 'coding-agent',
  policyRef: 'pol_example00001',
  messages: [{ role: 'user', content: [{ type: 'text', text: 'fix the login bug' }] }],
});
if (result.ok) {
  console.log(result.value.candidateId, result.value.routingState);
} else {
  console.error(result.error.code, result.error.status, result.error.retryable);
}
```

Streaming:

```ts
const stream = await client.invoke(request, { stream: true });
if ('cancel' in stream) {
  for await (const chunk of stream) handle(chunk.event);
}
```

Every call returns an explicit `{ ok: true, value }` or `{ ok: false, error }`
result; errors are never thrown for HTTP or transport failures. Error mapping
and stream semantics are shared with the Python SDK through the fixtures in
`sdk/parity/` (see the repository distribution guide).
