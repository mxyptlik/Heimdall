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

Owners and admins set these on the **Models** page.

- **What matters most:** best quality, balanced or save money.
- **Only models I choose:** tick them in a list. Otherwise Heimdall may use any.
- **Models to never use:** always left out.
- **Keep my data out of training:** use only computers, your own connections included, that say they neither keep nor train on what you send. It does not cover the task reader or the judge.
- **Connections:** use any of your [connected accounts](/docs/concepts/connections), prefer some, or use only some.
- **Spending cap:** set by the person who runs the server. A request that could pass it is refused before it is sent.

Rules are about models, never whole companies.

## For each key

| Limit               | What it does                                       |
| ------------------- | -------------------------------------------------- |
| What it is for      | Use models, only see requests, or both. Fixed      |
| Models              | A shorter list than the workspace's                |
| Spending            | An amount for each day, week or month, or in total |
| Requests per minute | On top of the workspace's own limit                |
| Expiry              | 90 days unless you choose otherwise                |

You can pause a key, delete it, or replace it. Replacing gives a new secret with the same limits, and the old one can keep working for a while so you can swap it over. Every change to a key is recorded.

## For people

| Role      | Can                                                   |
| --------- | ----------------------------------------------------- |
| Viewer    | See the workspace, its log and its spending           |
| Developer | Also create and manage their own keys                 |
| Admin     | Also manage everyone's keys, people and model choices |
| Owner     | Everything in the workspace                           |

Removing a person revokes the keys they created.

## Deleting

An owner can delete a workspace on its Settings page. Its keys stop at once, and its log is erased soon after. You can delete your own account on the Your account page, unless you are the only owner of a workspace: delete it or name another owner first. Neither can be undone.
