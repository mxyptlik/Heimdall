# @heimdall/web — public site, docs and console (FE009 scaffold)

> The gateway described here was removed on 2026-12-24. Pages under `/console` and `/admin` have no server until they are connected to `apps/api`. Pages under `/workspaces` use it already.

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

## Routes in this scaffold

| Route        | State                                                                        |
| ------------ | ---------------------------------------------------------------------------- |
| `/`          | Landing (FE029 scaffold); evidence-qualified copy, conceptual routing figure |
| `/docs`      | Navigation stub until FE014/FE031/FE032                                      |
| `/models`    | Stub until FE030/FE039; no fabricated catalog                                |
| `/self-host` | Stub until FE030/FE048; license decision pending                             |
| `/console`   | Explicitly unavailable until FE034/FE035/FE010                               |

Every stub says what is unavailable rather than rendering a fake success state. Mock billing and
demo data are never presented as live.

## Assets

Brand/illustration/social delivery copies live under `public/` and are recorded with provenance and
checksums in [`ASSETS.md`](ASSETS.md). Masters stay in `design/`; do not edit the copies divergently.
