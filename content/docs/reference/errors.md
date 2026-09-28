---
title: Error reference
description: The typed error vocabulary and what each failure means for your application.
slug: reference/errors
tags:
  - reference
  - errors
version: v1
updated: 2026-09-25
order: 30
---

# Error reference

Every failure returns a uniform envelope with a code, a message, a `requestId` and a `retryable`
flag. The `requestId` is the fastest way to correlate a failure with your activity view.

| Code                         | HTTP | Meaning                                              | Safe to retry?                            |
| ---------------------------- | ---- | ---------------------------------------------------- | ----------------------------------------- |
| `INVALID_REQUEST`            | 400  | The request did not satisfy its schema.              | No — fix the request.                     |
| `UNSUPPORTED_OPTION`         | 400  | An option is outside the supported subset.           | No.                                       |
| `POLICY_DENIED`              | 403  | A policy, pin or egress rule refused dispatch.       | No — adjust the policy or request.        |
| `NO_ELIGIBLE_MODEL`          | 422  | No candidate satisfied the hard gates.               | No — change the policy or inputs.         |
| `INSUFFICIENT_EVIDENCE`      | 422  | A required measurement is missing or stale.          | No — publish evidence.                    |
| `ESSENTIAL_TOOLS_DO_NOT_FIT` | 422  | Essential tools exceed the token budget.             | No — raise the budget or drop essentials. |
| `CONTEXT_OVERFLOW`           | 413  | The request is larger than the accepted bound.       | No.                                       |
| `BUDGET_EXCEEDED`            | 429  | The request would exceed a hard cap.                 | After the cap changes.                    |
| `DEADLINE_EXCEEDED`          | 504  | The total deadline elapsed.                          | Possibly, as a new request.               |
| `PROVIDER_UNAVAILABLE`       | 502  | The provider failed or was unreachable.              | Possibly.                                 |
| `PROVIDER_PROTOCOL_ERROR`    | 502  | The provider's response did not match the protocol.  | No without investigation.                 |
| `STREAM_INTERRUPTED`         | 502  | The stream ended before a terminal event.            | See below.                                |
| `STALE_PREPARED_ROUTE`       | 410  | The prepared decision no longer matches the request. | No — prepare again.                       |
| `IDEMPOTENCY_CONFLICT`       | 409  | The same key was reused with a different payload.    | No — use a new key.                       |
| `CATALOG_STALE`              | 503  | No active catalog snapshot is available.             | After publication.                        |
| `CANCELLED`                  | 499  | The caller cancelled.                                | Only by explicit user action.             |

## Interruptions are not retries

An `interrupted` result (or a `STREAM_INTERRUPTED` attempt) carries the content that was already
delivered. Do **not** silently retry it onto another model: that would duplicate or splice output.
Surface the interruption, preserve what was shown, and let the caller decide.

## Duplicate requests

Send an idempotency key. A repeat with the same payload replays the prior result; the same key with a
different payload is a conflict. Do not restart a committed or uncertain answer automatically. The gateway can use bounded eligible
fallbacks before content is committed; that is distinct from replaying the same idempotency key.
