---
title: How a model is chosen
description: The four steps that pick a model, and when a conversation moves to another one.
slug: concepts/routing
tags:
  - concepts
  - routing
version: v1
updated: 2026-12-24
order: 10
---

# How a model is chosen

Ask for the model `auto` and Heimdall chooses, using published test scores and prices:

1. **Remove** every model that cannot take the request: not on your list, no tool or image support, too small for the text, or too costly for what is left to spend.
2. **Drop weak models**, below a pass mark for this kind of work.
3. **Keep the ones close to the best** of what is left.
4. **Take the cheapest** of those.

If none reaches the pass mark, the strongest model allowed is used. A request is refused only when no allowed model can take it, and the error says why.

## How close is close enough

| Model name      | What it accepts                            |
| --------------- | ------------------------------------------ |
| `auto`          | What your workspace chose, or balanced     |
| `auto:best`     | The strongest                              |
| `auto:balanced` | Close to the strongest                     |
| `auto:save`     | Further off, but still above the pass mark |

You can also name a model yourself. A model you name is never swapped for another.

If your workspace has [connected its own accounts](/docs/concepts/connections), only models they can serve are considered.

## Staying on one model

A conversation keeps its model, so nothing is lost between messages. It moves only for a reason: the model is failing or no longer allowed, it is clearly too weak for a new task, or moving would save a lot.

## What it does not do

It does not run your tools or change your messages. The scores are estimates, and they do not update themselves.

Continue with [the rules you set](/docs/concepts/policies) or [cost and the log](/docs/concepts/activity-and-cost).
