---
title: Error reference
description: What each error code means and whether to try again.
slug: reference/errors
tags:
  - reference
  - errors
version: v1
updated: 2026-12-24
order: 30
---

# Error reference

Every error has a code and a message, in the shape your client expects.

| Code                     | Status | Meaning                                                                  | Try again?                                |
| ------------------------ | ------ | ------------------------------------------------------------------------ | ----------------------------------------- |
| `INVALID_REQUEST`        | 400    | Something in the request is wrong. The message says what.                | No. Fix it                                |
| `NO_SUITABLE_MODEL`      | 400    | No allowed model can take this request.                                  | No. Change the request or your rules      |
| `MODEL_CANNOT_READ_THIS` | 400    | The model you named cannot take this request.                            | No. Name another or use `auto`            |
| `NO_PRIVATE_HOST`        | 403    | The model has no computer that promises not to train on your data.       | No. Name another or use `auto`            |
| `PROVIDER_REJECTED`      | 400    | The model's provider refused the request.                                | No. Fix it                                |
| `UNAUTHENTICATED`        | 401    | The key is missing, wrong, expired or revoked.                           | No. Check the key                         |
| `BUDGET_EXCEEDED`        | 402    | It could pass the workspace's spending cap.                              | After the cap is raised                   |
| `KEY_LIMIT_EXCEEDED`     | 402    | It could pass this key's own limit.                                      | After the limit is raised or starts again |
| `KEY_PAUSED`             | 403    | The key is paused.                                                       | After it is turned on again               |
| `KEY_ONLY_READS`         | 403    | The key may only read the log.                                           | No. Use another key                       |
| `KEY_HAS_NO_MODEL`       | 403    | None of the key's models may be used in this workspace.                  | No. Change the key's list                 |
| `MODEL_NOT_ALLOWED`      | 403    | Your rules do not allow the model you named.                             | No                                        |
| `WORKSPACE_SUSPENDED`    | 403    | The workspace is suspended.                                              | No. Ask whoever runs the server           |
| `CONNECTION_NOT_ALLOWED` | 403    | The connection the request named is not allowed for it.                  | No                                        |
| `KEY_HAS_NO_CONNECTION`  | 403    | The key's connections are not valid or not allowed here.                 | No. Change the key or the workspace       |
| `MODEL_NOT_FOUND`        | 404    | There is no such model.                                                  | No                                        |
| `REQUEST_TOO_SLOW`       | 408    | The request took too long to arrive.                                     | Yes                                       |
| `REQUEST_IN_PROGRESS`    | 409    | The first request with that `Idempotency-Key` is still running.          | Yes, shortly                              |
| `OUTCOME_UNKNOWN`        | 409    | The first request with that key may have been charged but has no answer. | Your choice, with a new key               |
| `RESPONSE_EXPIRED`       | 409    | That request worked, but its answer is no longer kept.                   | With a new key, and it is charged again   |
| `REQUEST_TOO_LARGE`      | 413    | The request is too big.                                                  | No                                        |
| `IDEMPOTENCY_KEY_REUSED` | 422    | That `Idempotency-Key` was used for a different request.                 | Yes, with a new key                       |
| `BUDGET_BUSY`            | 429    | Other running requests are holding the rest of the budget.               | Yes, shortly                              |
| `TOO_MANY_REQUESTS`      | 429    | Too many requests this minute.                                           | Yes, after `Retry-After`                  |
| `TOO_MANY_RUNNING`       | 429    | Too many requests are running at once.                                   | Yes, after `Retry-After`                  |
| `TOO_MANY_WRONG_KEYS`    | 429    | Too many wrong keys came from this address.                              | With the right key, at once               |
| `PROVIDER_BUSY`          | 429    | The model's provider is busy.                                            | Yes, shortly                              |
| `PROVIDER_REFUSED`       | 502    | The provider did not accept the request.                                 | Yes                                       |
| `PROVIDER_FAILED`        | 502    | The call broke off. It may have been charged.                            | Your choice: it could be charged twice    |
| `NO_SUITABLE_CONNECTION` | 503    | None of the workspace's connections can serve the model now.             | Later, or after changing your connections |
| `LEDGER_UNAVAILABLE`     | 503    | Spending could not be checked, so nothing was sent.                      | Yes                                       |

See [safe retries](/docs/concepts/idempotency-and-streaming) before you repeat a request that may have been charged.
