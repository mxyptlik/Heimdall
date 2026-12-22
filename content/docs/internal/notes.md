---
title: Internal notes
description: Operator-only notes that must never appear in public search, sitemaps or llms.txt.
slug: internal/notes
tags:
  - internal
version: v1
updated: 2026-09-25
order: 99
private: true
---

# Internal notes

This page is `private: true`. The docs pipeline excludes it from the search index, `llms.txt` and
the sitemap. It exists to prove private content is filtered from public indexes.

- Do not include secrets here either; this file is still committed.
- Operator configuration and provider credentials live in secret storage, never in the repository.
- Final external inputs are collected at the final activation milestone.
