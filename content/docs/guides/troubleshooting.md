---
title: Troubleshooting
description: What each failure means, what to check first, and what information support needs.
slug: guides/troubleshooting
tags:
  - guide
  - errors
  - support
version: v1
updated: 2026-09-26
order: 23
---

# Troubleshooting

Start with the request id. Every error envelope carries one, and it is the only
correlation identifier support can use. Add a brief description and the affected operation;
never send provider keys, API keys or sensitive prompts.

## The request never reached a model

Work through these in order; the console readiness page shows the same state.

1. **Is there a provider connection?** Without one, inference is correctly reported
   as not ready. Add a connection under Connections.
2. **Is a policy version published?** A request names a policy reference; an
   unpublished reference is refused.
3. **Is the key valid and scoped to this application?** A key belongs to one
   application in one workspace.
4. **Does the policy admit the request?** A quality floor, latency ceiling, egress
   list or budget cap can each refuse it. The refusal names the gate.

## `401 Unauthenticated`

The key is missing, revoked, expired, or from another tenant. Revocation is
immediate: a revoked key fails on the next request, not at the end of a window.

## A policy or eligibility refusal

The request was understood and refused. The code names which rule fired:

- a **quality floor** was not met by any eligible candidate;
- a **latency** or **reliability** bound excluded every candidate;
- the **egress** rule excluded every candidate for the requested region or provider;
- the **budget** hard cap would be exceeded.

Inspect the typed code as well as HTTP status: policy refusal can be `403`, no eligible model or
insufficient evidence `422`, and a budget refusal `429`. These do not all use the same status.
Do not retry blindly;
change the policy deliberately or relax the request.

## `409 Conflict`

Usually a state transition that is not allowed, such as moving a support ticket
from `resolved` back to `waiting_on_customer`. The current state is the truth; read
it back rather than assuming.

## `428 Precondition Required`

A destructive action needs a fresh re-authentication — workspace deletion is the
common case. This is deliberate: an old session must not be able to delete data.

## The result says `interrupted`

The answer was cut short. The delivered prefix is preserved and must not be shown
as a complete answer. Nothing is retried automatically, and a second model is
never spliced onto a committed prefix.

## The result says `uncertain`

The attempt may have been charged but the outcome is unknown. No automatic retry
is offered, because a retry could pay twice. Check the activity record for the
certainty and the recorded cost.

## The cost looks wrong

Cost certainty is labelled `estimated`, `reserved`, `confirmed` or `uncertain`.
Only `confirmed` is what was charged. Compare against the activity entry rather
than the estimate shown before the call.

## The stream stops without finishing

A proxy can close a connection cleanly. If no terminal frame arrived, treat the
output as incomplete. The console playground labels this state explicitly.

## Still stuck

Raise a ticket from the console support page and include the request id. Do not
include secrets. A support response is not a request for your provider credentials.
