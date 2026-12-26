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

Calls on a workspace's own connected accounts count against the workspace's cap too, unless the person who runs the server counts them against a limit of your own instead. With that on, calls on a subscription plan are never stopped by a money limit, so a plan that charges your balance can go past it.

A call that never started costs nothing. If the real cost is not known, for example after a crash, the whole hold counts as spent until the real cost is found.

## The log

Each request that reached a model has a line: when, which key, which model, how it ended, the tokens and the cost. Open one to see why that model was chosen. `GET /v1/requests/{id}` also gives your program the models that were considered and why others were left out.

The log never holds what was asked or answered. Requests refused before a model was chosen are not in it.

## Usage

The Usage page adds it up: spending, requests and tokens for the last day, week, month or year, split by model, key, person or kind of work. A person's usage is what was done with the keys they made. Everyone in a workspace can see its usage and its log, but they never see another workspace's.

Your program can read the same numbers with its key: `GET /v1/usage/history?period=month&by=model`. `period` is `day`, `week`, `month` or `year`, and `by` is `model`, `key` or `task`. A key made only for using models sees only its own.

The Requests page can save its list as a CSV file for a spreadsheet, up to the latest 10,000.

You can set the limits on [each key](/docs/concepts/policies).
