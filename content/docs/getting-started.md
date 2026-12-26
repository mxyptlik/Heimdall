---
title: Getting started
description: What Heimdall is, and how to send a first request.
slug: getting-started
tags:
  - guide
  - setup
version: v1
updated: 2026-12-24
order: 1
---

# Getting started

Heimdall sits between your AI agent and the models it uses. For each piece of work it picks the best value model, stays on it until the work changes, and gives you a receipt. Your agent keeps its messages and runs its own tools.

## Make a first request

1. Sign in on the [workspaces page](/workspaces) with the Google account that was invited. The person who runs your Heimdall server creates the workspace and sets its spending cap.
2. Create an API key. Choose what it may do, how much it may spend, which models it may use and when it expires. The key is shown once, so save it on your server.
3. To pay with your own provider accounts, an owner or admin can [connect them](/docs/concepts/connections). This is optional.
4. Point your agent or program at Heimdall's address, with that key and the model name `auto`.

- [Python quickstart](/docs/guides/quickstart-python)
- [TypeScript quickstart](/docs/guides/quickstart-typescript)
- [Coding agents and other recipes](/docs/guides/recipes)

## See what happened

The workspace's log lists every request that reached a model: which key sent it, which model answered, why, and what it cost. It never holds what was asked or answered.

If a request fails, look up its code in the [error reference](/docs/reference/errors).

## Before you rely on it

This is an early version. It has not yet been shown to save money or give better answers on real work.
