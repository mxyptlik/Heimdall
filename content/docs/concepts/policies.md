---
title: The rules you set
description: Which models may be used, what each key may do, and how much may be spent.
slug: concepts/policies
tags:
  - concepts
  - policy
version: v1
updated: 2026-12-24
order: 11
---

# The rules you set

Heimdall chooses only inside your rules.

## For the workspace

- **My models:** the models to choose from. Empty means any.
- **Never use:** models that are always left out.
- **Setting:** best, balanced or save.
- **Never train on our data:** use only computers that neither keep nor train on what you send.
- **Spending cap:** set by the person who runs the server. A request that could pass it is refused before it is sent.

Rules are about models, never whole companies.

## For each key

| Limit               | What it does                                       |
| ------------------- | -------------------------------------------------- |
| Access              | Call models, only read the log, or both            |
| Models              | A shorter list than the workspace's                |
| Spending            | An amount for each day, week or month, or in total |
| Requests per minute | On top of the workspace's own limit                |
| Expiry              | 90 days unless you choose otherwise                |

You can pause a key, revoke it, or replace it. Replacing gives a new secret with the same limits, and the old one can keep working for a while so you can swap it over. Every change to a key is recorded.

## For people

| Role      | Can                                                   |
| --------- | ----------------------------------------------------- |
| Viewer    | See the workspace, its log and its spending           |
| Developer | Also create and manage their own keys                 |
| Admin     | Also manage everyone's keys, people and model choices |
| Owner     | Everything in the workspace                           |

Removing a person revokes the keys they created.
