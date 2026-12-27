# Group c: screens, speed, load, growth and security

Needs what `system-tests/README.md` needs. Stand-ins only; no live calls; made-up data.

## Screens, once

Playwright goes into uv's cache and `~/.cache/ms-playwright`, not into the project. The website
is built into its own folder, with the API address the screen files use.

```bash
pnpm install --frozen-lockfile && pnpm typecheck
HEIMDALL_API_URL=http://127.0.0.1:8611 HEIMDALL_WEB_BUILD_DIR=.next-system \
  HEIMDALL_SITE_URL=http://localhost:3611 pnpm --filter @heimdall/web build
git status --short apps/web   # the build may rewrite tsconfig.json or next-env.d.ts: restore them
uv run --project apps/api --with playwright python -m playwright install --with-deps chromium
```

## Run

From the repository root, with `TEST_DATABASE_URL` set.

```bash
PW="uv run --project apps/api --with playwright python"
# Screens: one file at a time (they share ports 8611 and 3611), beside other groups.
for f in system-tests/c/screens_*.py; do $PW "$f"; done

# Beside anything:
apps/api/.venv/bin/python system-tests/c/security.py

# ALONE, one at a time, on a quiet machine (timing and load):
for f in speed load growth; do apps/api/.venv/bin/python system-tests/c/$f.py; done
```

`SCREENS_DEV=1` uses `next dev` instead of a build (slow; for writing cases). `SCREENS_SHOTS=folder` saves a picture of each failed screen. `PERF_OUT=file` saves the numbers;
give that file as `SPEED_BASELINE` next time to check TL-204.

About a minute each: the screen files (more for `screens_workspace.py` and `screens_access.py`)
and `security.py`. `speed.py` and `load.py` take several minutes. `growth.py` takes a few minutes
at its default size. For the full cases:
`STORAGE_REQUESTS=100000 SOAK_SECONDS=7200 apps/api/.venv/bin/python system-tests/c/growth.py`.

Bounds: load stops at `LOAD_MOST` callers (1600) or the first errors; storage is capped at
200,000 requests; every load stops with under 5 GB free. Each file drops its database.

## Not automated

- TL-186: whether the pages' claims match the server (read them).
- TL-192: nothing beyond the snippet and address per agent.
- TL-193: models, connections, expiry, key limit and revoke in the dialogs.
- TL-195: auto switch on and off, disable, reorder, models off, remove, plan and usage lines.
- TL-191 and TL-199: own-key spending off.
- TL-201: contrast and what a screen reader says.
- TL-215: the Secure cookie flag, which needs https.

These scripts were written against the code and only syntax-checked. On a first run, a failure
may be a wrong selector or assumption: check that before calling it a bug.
