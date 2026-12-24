# @heimdall/web — public site, docs and console (FE009 scaffold)

> The gateway described here was removed on 2026-12-24. Pages under `/console`, `/admin`, `/signin` and `/signup` lead to `/workspaces` unless `HEIMDALL_CONSOLE_API_URL` names a server that still answers `/console/v1`. Pages under `/workspaces` use `apps/api`.

React + TypeScript + Next.js (App Router). This package is the browser/presentation surface. It is
**not** a second business backend: it consumes versioned gateway APIs (`/v1`, `/console/v1`) and
must never import gateway internals. Session-authenticated server routes, when they arrive, are
thin presentation/session adapters only.

## Commands

```bash
pnpm --filter @heimdall/web dev         # http://localhost:3000
pnpm --filter @heimdall/web build       # production build (route smoke)
pnpm --filter @heimdall/web typecheck   # tsc --noEmit
pnpm --filter @heimdall/web test        # vitest (boundary + component tests)
```

From the repo root, `pnpm test:web` runs all three in sequence and is part of `pnpm ci`.

## Environment rules (FE009)

- Only `NEXT_PUBLIC_*` variables reach the browser. Never put gateway/provider credentials,
  database URLs or session secrets behind a public prefix.
- `test/boundaries.test.ts` fails if a server-secret name is referenced with a public prefix, or if
  web source imports `apps/api` or `deepseek-harness`.
- The app builds and runs without any provider key; live inference is a gateway concern.

## Pages

| Pages                                              | What they are                                           |
| -------------------------------------------------- | ------------------------------------------------------- |
| `/`, `/product`, `/models`, `/setup`, `/self-host` | What Heimdall is and how to start                       |
| `/docs`                                            | The guides, from `content/docs`                         |
| `/trust`, `/support`, `/changelog`, `/legal/…`     | Written by hand. Keep them true when the server changes |
| `/status`                                          | Asks the server on each visit whether it is up          |
| `/workspaces`                                      | Keys, models, people, limits and the log                |

Set `HEIMDALL_SITE_URL` to the website's own address when building. The site map, `robots.txt` and link previews use it. `test/links.test.ts` fails if a page links to one that does not exist or is switched off.

## Assets

Brand/illustration/social delivery copies live under `public/` and are recorded with provenance and
checksums in [`ASSETS.md`](ASSETS.md). Masters stay in `design/`; do not edit the copies divergently.
