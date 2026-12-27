# System tests

Scripts for the cases in `docs/test-library.md`. They start the real API server against a
throwaway database, with stand-ins for every provider, the decision model, Google sign-in and
mail. Calls to any other host are redirected to the stand-in or blocked. The harness removes every key,
token, mail and server setting from its own environment before it starts anything. No real keys are read.
`a/smoke.py` checks the harness itself.

## Backup cases

`b/backup.py` needs `pg_dump` and `pg_restore` of the server's major version on `PATH`.

## Run one group

Needs PostgreSQL and `TEST_DATABASE_URL` (a user that may create databases), and the API's
development environment (`uv sync` in `apps/api`). From the repository root:

```bash
apps/api/.venv/bin/python system-tests/a/formats.py            # one file
apps/api/.venv/bin/python system-tests/a/formats.py TL-001     # some cases
for f in system-tests/a/*.py; do apps/api/.venv/bin/python "$f" & done; wait   # a group
```

Each case prints `TL-000 PASS`, `FAIL reason` or `SKIP reason`, then a total. The exit code is 1
if any case failed. `KEEP_LOGS=1` keeps the server logs of a failed run.

Each file has its own database, ports and stand-in, so files run side by side.

## Write a file

Put it in your group's folder and start it with:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lib.harness import Suite, run

suite = Suite()
```

End with `run(suite)`. See the top of `lib/harness.py`, and the `Test`, `Workspace` and `StandIn`
classes there, for what a case can do.
