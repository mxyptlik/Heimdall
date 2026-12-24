---
title: Recipes
description: Connect a coding agent, say what kind of work a request is, retry safely, and report how it went.
slug: guides/recipes
tags:
  - guide
  - python
  - patterns
version: v1
updated: 2026-12-24
order: 22
---

# Integration recipes

Heimdall chooses the model. Your application keeps its messages, its tools and its agent loop. Start with the [Python](/docs/guides/quickstart-python) or [TypeScript](/docs/guides/quickstart-typescript) quickstart.

## Coding agents

Any agent that lets you set a server address works: give it your Heimdall address, a workspace key and the model name `auto`. Claude Code uses the Anthropic format at `/v1/messages`. Codex uses `/v1/responses`. OpenCode and most others use `/v1/chat/completions`. The exact settings for these three are in the [API guide](https://github.com/mxyptlik/Heimdall/blob/master/apps/api/README.md#connect-an-agent).

A conversation stays on its model while the work stays the same, so nothing is lost between messages.

## Say what you want

Three model names change how Heimdall weighs price against quality: `auto` follows your workspace's choice, and the others are listed at `GET /v1/models`. Two optional headers help it choose:

- `Heimdall-Task` names the kind of work, such as `sql-hard`.
- `Heimdall-Session` names the conversation, so that Heimdall recognises it for certain.

## Chat and RAG

Send the messages you have put together, including any text you retrieved. Heimdall does not fetch documents. Models that cannot hold the whole request are left out.

## Retry safely

Send an `Idempotency-Key` header. Sending the same key with the same request again returns the first answer and is not charged twice. The same key with a different request is refused.

## Report how it went

The reply's `Heimdall-Request-Id` header names the request. Tell Heimdall how it turned out:

```bash
curl "$HEIMDALL_BASE_URL/v1/requests/$REQUEST_ID/outcome" \
  -H "Authorization: Bearer $HEIMDALL_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"source": "tests", "result": "success"}'
```

`GET /v1/requests/$REQUEST_ID` shows which models were considered, why this one was chosen and what it cost.
