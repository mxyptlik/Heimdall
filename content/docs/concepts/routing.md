---
title: How a request is routed
description: Eligibility, hard policy gates, ranking and retention — and how expected cost is ranked after hard requirements.
slug: concepts/routing
tags:
  - concepts
  - routing
version: v1
updated: 2026-09-25
order: 10
---

# How a request is routed

1. **Authenticate and snapshot.** The gateway resolves your tenant from the key and reads one
   immutable policy snapshot and one catalog snapshot. Nothing is re-read mid-decision.
2. **Understand the request.** A bounded classifier derives continuity, intent, risk and tool-need
   features. If the classifier is unavailable, routing degrades safely rather than guessing.
3. **Apply hard gates.** Candidates that fail a quality floor, a latency/reliability bound, an egress
   rule, an allow/deny/pin, a capability requirement or a freshness requirement are removed.
4. **Rank the rest.** Remaining eligible candidates are ranked by expected total cost using available
   price and workload evidence. Cost never overrides a hard requirement.
5. **Return the decision.** The result names the selected candidate, the exact tools to expose, the
   ranked fallbacks, the reason codes and the dependency versions.

## Retention

Coding-agent requests retain the selected model across a continuing task by default. A caller may
request reevaluation; this is the only case where an authorized switch happens mid-task. Chat and
RAG generally select per invocation.

## What the decision does not do

It does not execute tools, it does not change your conversation history, and it does not "upgrade"
to a different model after output has been delivered. A committed answer is interrupted, never
spliced onto a second model's text.

Continue with [policies](/docs/concepts/policies) or the [error reference](/docs/reference/errors).
