---
title: Safe retries and streaming
description: How a repeated request is charged once, and how to tell a finished stream from a broken one.
slug: concepts/idempotency-and-streaming
tags:
  - concepts
  - api
  - streaming
version: v1
updated: 2026-12-24
order: 12
---

# Safe retries and streaming

## Safe retries

Send an `Idempotency-Key` header with a new value for each new request. If the connection drops, send the same request with the same key:

- If the first one finished, you get its answer again and pay once. Answers are kept for 24 hours.
- If it is still running, you get `REQUEST_IN_PROGRESS`.
- If nobody knows how it ended, you get `OUTCOME_UNKNOWN`. It may have been charged, so decide before you send it again.

The same key with a different request is refused. Without the header, every request is new.

## Streaming

Ask for a stream the way your client normally does. A stream that is cut off ends with an error event, so it never looks complete. Heimdall does not join a second model's words onto a first model's answer.

If you close a stream, the call to the model stops too.

See the [error reference](/docs/reference/errors) for each code.
