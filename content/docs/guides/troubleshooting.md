---
title: Troubleshooting
description: What to check first when a request fails, costs too much or uses the wrong model.
slug: guides/troubleshooting
tags:
  - guide
  - errors
  - support
version: v1
updated: 2026-12-24
order: 23
---

# Troubleshooting

Every reply that reached a model carries a `Heimdall-Request-Id` header. Use it to find the request in the log. Never send anyone your key or a private prompt.

## The key is refused

It may be mistyped, expired, revoked or paused. The **API keys** page shows each key's state. A key that may only read the log cannot call models.

## The spending limit is reached

`BUDGET_EXCEEDED` is the workspace's cap and `KEY_LIMIT_EXCEEDED` is the key's own limit. Heimdall holds the most a request could cost, so a request can be refused while a little is left. Ask for a shorter answer, or raise the limit.

## No model can take the request

The message says what ruled the models out, such as images, length, or your own list. Allow another model or change the request.

## It chose a model you did not expect

Open it on the **Requests** page to see the reason. On the **Models** page, choose what matters most, pick the models Heimdall may use, or add one to **Models to never use**.

## The stream stopped early

If it did not end normally, treat the answer as incomplete. It may have been charged.
