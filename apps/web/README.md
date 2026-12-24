# @heimdall/web: the website

The public pages, the guides, and the `/workspaces` pages where people manage keys, models and other people and see their usage. React, TypeScript and Next.js.

It has no database and no rules of its own. Every page under `/workspaces` asks `apps/api`, passing on the visitor's sign-in cookie, and `apps/api` decides what is allowed. Its settings are at the end of [.env.example](../../.env.example).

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
| `/workspaces`                                      | Keys, models, people, usage, the log and settings       |

Set `HEIMDALL_SITE_URL` to the website's own address when building. The site map, `robots.txt` and link previews use it. `test/links.test.ts` fails if a page links to one that does not exist or is switched off.

## Assets

Brand/illustration/social delivery copies live under `public/` and are recorded with provenance and
checksums in [`ASSETS.md`](ASSETS.md). Masters stay in `design/`; do not edit the copies divergently.
