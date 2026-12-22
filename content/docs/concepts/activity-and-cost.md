---
title: Activity and cost
description: Requests, decisions, attempts, and why estimated, reserved, confirmed and uncertain amounts are separate.
slug: concepts/activity-and-cost
tags:
  - concepts
  - usage
version: v1
updated: 2026-09-25
order: 12
---

# Activity and cost

The console shows **requests**, not managed tasks. Each request links to its decision and its
attempts. An attempt commits when the first content arrives, so a failure after commit is shown as an
interruption with the delivered prefix preserved, never as a success and never retried onto another
model invisibly.

## Four kinds of money

Keeping these separate is a product guarantee, not a formatting choice:

- **estimated** — what routing predicted before dispatch.
- **reserved** — what was held against your cap for an in-flight attempt.
- **confirmed** — what the provider reported.
- **uncertain** — an attempt that possibly started but whose outcome is unknown (for example a crash
  or a disconnect). It stays uncertain rather than becoming zero.

Classifier and retry cost is attributed too. If a price is unknown, the amount stays unknown; it is
never coerced to zero.

## Budgets and limits

Enforced caps are hard: admission is refused when a request would exceed them. Mock billing is a
demo ledger and **never** changes real caps or entitlement. Continue with
[policies](/docs/concepts/policies).
