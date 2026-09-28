---
title: Mock billing isolation
description: Why the demonstration billing domain can never touch real spend, and how to tell it apart from a real payment path.
slug: concepts/mock-billing
tags:
  - concepts
  - billing
  - safety
version: v1
updated: 2026-09-26
order: 14
---

# Mock billing isolation

Billing in this build is a **demonstration**. There is no payment gateway, no card
or bank detail is collected, and no commercial price is published. The point of
this page is to be precise about the boundary, because a billing screen is exactly
where a false impression is most costly.

## Two separate ledgers

| Ledger                  | What it holds                                      | Can it spend real money?  |
| ----------------------- | -------------------------------------------------- | ------------------------- |
| Demonstration billing   | Plans, subscriptions, demo balances, demo payments | No                        |
| Budget and usage ledger | Real reservations, attempts and confirmed cost     | It is the real accounting |

The demonstration domain is isolated. A demo checkout cannot call the gateway, and
it cannot change the real budget authority. Accepting a demo payment does not
increase any real balance, and a demo balance is not spendable against a provider.

## What the numbers mean

- A **demo balance** is a fixture for the interface. It is not a credit.
- A **demo payment** is recorded so the interface can show a state change. It is
  never counted as revenue.
- A **reservation** on the real ledger is a promise to spend against a hard cap.
  A **confirmed cost** is what was actually charged.

Anything described as estimated is an estimate. Cost certainty is labelled
`estimated`, `reserved`, `confirmed` or `uncertain`, and an uncertain outcome
offers no automatic retry — the attempt may already have been charged.

## Why this matters for a shared budget

The platform-funded mode runs against a bounded test budget. A demonstration
payment must never be able to refill it, and the analytics that count funnel
events must never fold a demo checkout into a revenue figure. Both rules are
enforced in code, not by convention.

## Rules the interface follows

- Every billing screen states that it is a demonstration.
- No price, plan or discount is presented as an offer.
- A mock success is labelled a mock success, never a receipt.
