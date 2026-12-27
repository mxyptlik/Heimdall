---
title: Model profiles and evidence
description: What Heimdall knows about each model, where it comes from, and what it cannot tell you.
slug: concepts/model-profiles
tags:
  - concepts
  - models
  - evidence
version: v1
updated: 2026-12-24
order: 13
---

# Model profiles and evidence

Heimdall compares about 300 models. For each one it keeps what the model can do, what it costs and how it scored in public tests.

## Read a model profile

| Fact             | What it tells you                          | What it does not tell you              |
| ---------------- | ------------------------------------------ | -------------------------------------- |
| Abilities        | Whether it can use tools or read images    | How well it does so                    |
| Size             | How much text it can take and write        | That more text gives better answers    |
| Price            | The price of what goes in and comes out    | The final bill before the work is done |
| Published scores | How it did in public tests of similar work | How it will do on your work            |

## Where the data comes from

Abilities, sizes and prices come from OpenRouter. Scores come from public tests and papers. These facts are a snapshot: newly sold models are added by themselves, but the facts for the rest do not update. What your own connections offer is read from each provider, about hourly unless the server turns that off.

## What is missing

A model without a score for a kind of work gets an estimate from its other scores. On scores that were hidden from it, the ranking put about 86% of pairs in the right order, and about 70% among the strongest models. Nothing here is measured on your own work yet.

See [how a model is chosen](/docs/concepts/routing).
