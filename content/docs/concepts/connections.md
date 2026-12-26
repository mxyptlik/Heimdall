---
title: Your own provider accounts
description: Which accounts a workspace can connect, and how Heimdall chooses between them.
slug: concepts/connections
tags:
  - concepts
  - connections
version: v1
updated: 2026-12-26
order: 14
---

# Your own provider accounts

Owners and admins can connect an account on the **Connections** page: OpenRouter, OpenCode Go, OpenCode Zen, OpenAI, Anthropic, Google AI Studio or Vercel AI Gateway. Each needs an API key from that provider. Signing in with a ChatGPT or Claude subscription is not supported. The server must be set up to store keys; if it is not, the page cannot save one.

The key is stored encrypted and is not shown again.

## Who pays

With no connections, calls go through the OpenRouter account of whoever runs the server. Once you connect an account, requests go through your connections, and only models they can serve are used.

The [task reader and the judge](/trust), if turned on, still use the server's account.

## Which connection is used

A conversation stays on its connection where it can. Otherwise a plan with allowance left is used first, then the cheapest account that is paid by use. You can put connections in your own order, turn a model off for one of them, and see how much of a plan is used where the provider reports it.

When a plan runs out, Heimdall carries on with a pay-as-you-go connection, and you pay for what it uses. This is on by default. You can turn it off for each connection.

Not every provider has been tried with a real key, so test each one you connect.
