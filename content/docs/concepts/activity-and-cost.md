---
title: Cost and the log
description: How spending is held and counted, and what the log of requests shows.
slug: concepts/activity-and-cost
tags:
  - concepts
  - usage
version: v1
updated: 2026-12-24
order: 12
---

# Cost and the log

## How spending works

1. Heimdall works out the most a request could cost.
2. It holds that amount. If that would pass a cap, the request is refused and nothing is sent.
3. When the answer is done, the hold is replaced by the real cost.

A call that never started costs nothing. If the real cost is not known, for example after a crash, the whole hold counts as spent until the real cost is found.

## The log

Each request that reached a model has a line: when, which key, which model, how it ended, the tokens and the cost. Open one to see why that model was chosen. `GET /v1/requests/{id}` also gives your program the models that were considered and why others were left out.

The log never holds what was asked or answered. Requests refused before a model was chosen are not in it.

You can set the limits on [each key](/docs/concepts/policies).
