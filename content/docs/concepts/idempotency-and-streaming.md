---
title: Idempotency, prepared routes and streaming
description: How a retried request stays one attempt, how a prepared route is claimed, and how streaming differs from aggregated JSON.
slug: concepts/idempotency-and-streaming
tags:
  - concepts
  - api
  - streaming
version: v1
updated: 2026-09-26
order: 12
---

# Idempotency, prepared routes and streaming

## Idempotency

Send an `Idempotency-Key` header on an invocation. A retry carrying the same key and payload resolves
to the same attempt instead of a second one, so a dropped connection does not
start a new invocation. The key is scoped to the tenant and endpoint. Inspect a committed or
uncertain outcome before deciding whether to start new work; replay is not a guarantee that an
interrupted stream can resume from the last displayed character.

Without the header the gateway cannot tell a retry from a new request, and the
call is treated as new. The Python SDK uses `idempotency_key`; TypeScript uses `idempotencyKey`.
This is why the SDKs accept an idempotency
argument and the snippets in the setup hub always send one.

An idempotent replay returns the recorded outcome, including a refusal. It never
silently re-executes.

## Prepared routes

A route preparation returns a decision: the selected candidate, the tools to
expose, the fallbacks and the reasons. It does not invoke a provider.

You can either:

- send one combined request, which routes and invokes together, or
- prepare a route, then invoke it with the prepared token.

A prepared token is cryptographically bound to the stored decision and expires.
Presenting a token for a decision the tenant does not own, or presenting an
expired token, is refused rather than silently re-routed. The preview screen in
the console uses the dry-run form, which is why it never produces output.

## Streaming versus aggregated JSON

The same endpoint answers two ways, chosen by the `Accept` header:

- `application/json` returns one aggregated envelope with `status`, the actual
  candidate and the full event list. `status` is `completed` or `interrupted`.
- `text/event-stream` returns `data:` frames as they are produced, ending with a
  terminal frame.

Two rules matter when you consume the stream:

1. **An interrupted result is not a success.** It preserves the delivered prefix,
   and the prefix must not be presented as a completed answer. The gateway never
   splices a second model onto a committed prefix.
2. **A stream that ends without a terminal frame is incomplete.** A proxy can cut
   a connection cleanly; the client must treat that as unfinished rather than as a
   clean finish. A finish reason of `truncated`, `filtered`, `cancelled` or `error` also means
   the answer is incomplete, even if the provider transport ended normally.

Cancellation propagates: aborting the request stops the attempt, and the gateway
records what actually happened. The console playground's stop control uses a real
abort, not a cosmetic one.

## Errors and the request id

A failure uses one envelope shape with a stable code, a human message, a
`retryable` flag and a `requestId`. The `requestId` is what support needs; the
provider key and prompt are not. See the
[error reference](/docs/reference/errors) for each code and its recovery step.
