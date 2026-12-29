---
title: TypeScript quickstart
description: Send a first request with the official OpenAI client and see which model answered.
slug: guides/quickstart-typescript
tags:
  - guide
  - typescript
version: v1
updated: 2026-12-24
order: 21
---

# TypeScript quickstart

Heimdall speaks the same language as OpenAI's API, so you use the official `openai` package and point it at your Heimdall server. There is no Heimdall package to install.

## Install

```bash
npm install openai
```

Set `HEIMDALL_BASE_URL` to your server's address and `HEIMDALL_API_KEY` to a key from the **API keys** page of your workspace. Call Heimdall from your own server, never from a browser.

## Make a request

Ask for the model `auto`, and Heimdall picks one. The reply says which model answered.

```typescript
import OpenAI from 'openai';

const client = new OpenAI({
  baseURL: `${process.env.HEIMDALL_BASE_URL}/v1`,
  apiKey: process.env.HEIMDALL_API_KEY,
});
const { data, response } = await client.chat.completions
  .create(
    { model: 'auto', messages: [{ role: 'user', content: 'Explain this stack trace.' }] },
    // Send the same key again only to retry this same request.
    { headers: { 'Idempotency-Key': crypto.randomUUID() } },
  )
  .withResponse();
console.log('Answered by', response.headers.get('heimdall-model'));
console.log(data.choices[0]?.message.content);
```

## Continue building

The [recipes](/docs/guides/recipes) cover coding agents, saying what kind of work a request is, and safe retries.
