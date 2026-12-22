# @heimdall/docs — documentation pipeline (FE014)

Trusted, in-repo documentation pipeline. Content is authored as Markdown with a small YAML-subset
frontmatter block; the pipeline validates metadata and links, then generates the public search index,
`llms.txt`, a sitemap and a generated API reference. It never executes user content or MDX.

## Layout

```
content/docs/**/*.md        # authored guides (public and private)
packages/docs/src           # pure pipeline functions (parsed + tested)
packages/docs/bin/docs.mjs  # filesystem entrypoint
apps/web/public/            # generated: docs-search.json, llms.txt, sitemap.xml, generated/api-reference.md
```

## Frontmatter schema

```yaml
---
title: Getting started # required, <= 200 chars
description: ... # required, 10–300 chars
slug: getting-started # required, lowercase slug (folder/subpath allowed)
tags: # required, 1–12 strings
  - guide
version: v1 # required, v-prefixed or numeric
updated: 2026-09-25 # required, YYYY-MM-DD
order: 1 # optional navigation order
private: false # optional; true excludes from search/llms/sitemap
---
```

## Rules enforced

- Missing/invalid metadata fails the build.
- Duplicate slugs fail the build.
- Internal links must be `/docs/<slug>` and their `#anchor` must exist in the target page; relative
  links are rejected.
- Private pages are excluded from the search index, `llms.txt` and the sitemap.
- Generated output is compared byte-for-byte in `--check`, so drift is detectable in CI.

## Commands

```bash
pnpm --filter @heimdall/docs build
pnpm --filter @heimdall/docs test
pnpm --filter @heimdall/docs generate     # validate + write generated output
pnpm --filter @heimdall/docs check        # fail on drift
# or from the root:
pnpm docs:check
```
