---
title: Policies
description: Immutable, restrictive-only policy versions — quality floors, latency, egress and budget.
slug: concepts/policies
tags:
  - concepts
  - policy
version: v1
updated: 2026-09-25
order: 11
---

# Policies

A policy version is **immutable** and **restrictive-only**: a workspace may narrow the platform
baseline, never widen it. Publishing a new version never mutates an old one, and every decision
records the version it used.

## What a policy controls

- **Quality floor** — a maximum tolerated regression against a baseline.
- **Latency and reliability** — p95/p99 and success-rate bounds.
- **Risk minimum** — for elevated-risk requests.
- **Egress** — permitted regions and providers for completion and for the semantic classifier.
- **Budgets** — a hard cap and per-request bounds.
- **Allow / deny / pin** — explicit candidate constraints.

## Publishing

Publishing requires an authorized role and a validated rule. A concurrent edit is rejected with a
stale-revision error rather than overwriting a newer version. Earlier versions remain readable for comparison; this console does not expose a rollback or
application-rebinding operation. If a rule would widen an inherited constraint, the server rejects it.

See how the policy is applied in [how a request is routed](/docs/concepts/routing), and how spend is
reported in [activity and cost](/docs/concepts/activity-and-cost).
