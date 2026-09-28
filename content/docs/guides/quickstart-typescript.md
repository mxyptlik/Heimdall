---
title: TypeScript quickstart
description: Install the Heimdall TypeScript SDK, invoke a route, and consume a stream safely.
slug: guides/quickstart-typescript
tags:
  - guide
  - typescript
version: v1
updated: 2026-09-27
order: 21
---

# TypeScript quickstart

Use the SDK in your server-side application. Your browser should call your own server,
rather than receive a provider key or an application-scoped gateway secret.

## Use the workspace package

The SDK is not yet published to npm. Its current package is private and depends on
@heimdall/contracts through workspace resolution. A standalone npm install of the SDK folder
does not supply that dependency.

From this repository root, install the workspace and build its types:

```bash
pnpm install --frozen-lockfile
pnpm typecheck
```

Your server package in this workspace must declare @heimdall/sdk as a workspace dependency.
For another repository, use the repository packaging guide to build and supply both SDK and contracts
artifacts. Do not use a placeholder registry command as if a package has been released.

## Make a request

Set HEIMDALL_BASE_URL, HEIMDALL_API_KEY and HEIMDALL_POLICY_REF on your server.
The invoke method can return a stream or an aggregated result. Narrow that union, then
check ok before reading value. TypeScript errors use the error wrapper.

```typescript
import { HeimdallClient } from '@heimdall/sdk';

const client = new HeimdallClient({
  baseUrl: process.env.HEIMDALL_BASE_URL!,
  apiKey: process.env.HEIMDALL_API_KEY!,
});
const response = await client.invoke(
  {
    applicationProfile: 'coding-agent',
    policyRef: process.env.HEIMDALL_POLICY_REF!,
    messages: [{ role: 'user', content: [{ type: 'text', text: 'Explain this stack trace.' }] }],
  },
  { stream: false, idempotencyKey: crypto.randomUUID() },
);
if (!('ok' in response)) throw new Error('Expected an aggregated response.');
if (!response.ok) throw new Error(`${response.error.code}: ${response.error.message}`);

const result = response.value;
console.log(result.status, result.candidateId);
for (const event of result.events) {
  if (event.kind === 'text') process.stdout.write(event.delta);
}
if (result.status !== 'completed') {
  console.error('The response was interrupted. Check request activity before retrying.');
} else if (
  !result.events.some((event) => event.kind === 'finish' && event.reason === 'completed')
) {
  console.error(
    'The output is incomplete or truncated. Inspect the finish reason before continuing.',
  );
}
```

## Stream a response

This example stops after its first text fragment to demonstrate cancellation.
An error, refusal, cancellation or missing finish event must not be presented as success.

```typescript
import { HeimdallClient } from '@heimdall/sdk';

const client = new HeimdallClient({
  baseUrl: process.env.HEIMDALL_BASE_URL!,
  apiKey: process.env.HEIMDALL_API_KEY!,
});
const stream = await client.invoke(
  {
    applicationProfile: 'chat',
    policyRef: process.env.HEIMDALL_POLICY_REF!,
    messages: [{ role: 'user', content: [{ type: 'text', text: 'Explain caching.' }] }],
  },
  { stream: true, idempotencyKey: crypto.randomUUID() },
);
if (!(Symbol.asyncIterator in stream)) throw new Error('Expected a stream.');
for await (const chunk of stream) {
  if (chunk.event.kind === 'text') {
    process.stdout.write(chunk.event.delta);
    await stream.cancel();
    break;
  }
}
```

## Continue building

Use [recipes](/docs/guides/recipes) for integration patterns and
[streaming and idempotency](/docs/concepts/idempotency-and-streaming) for retry boundaries.
