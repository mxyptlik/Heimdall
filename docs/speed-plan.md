# Making Heimdall faster

Written 2026-12-24. OpenCode writes the code, one task per worktree. The supervising engineer reviews every diff, runs every test and measures again before anything is merged.

## Where the time goes

`python -m pytest -q -s tests/speed.py` in `apps/api`, with stand-in models that answer at once, on a two-core Windows computer that also runs the database and the callers. One run, so treat small differences as noise.

| Requests                             | Answered a second | Half within | Processor time each | Database trips each |
| ------------------------------------ | ----------------- | ----------- | ------------------- | ------------------- |
| Small, one at a time                 | 60                | 16 ms       | 11.5 ms             | 22                  |
| Small, 16 at once, one workspace     | 48                | 256 ms      | 12.0 ms             | 22                  |
| Small, 16 at once, eight workspaces  | 94                | 167 ms      | 9.1 ms              | 22                  |
| 230 KB agent request, one at a time  | 18                | 52 ms       | 38.4 ms             | 23                  |
| 230 KB, 16 at once, eight workspaces | 26                | 612 ms      | 37.3 ms             | 23                  |

Choosing the model is not the problem: it takes about 0.3 ms. These are:

1. **22 database trips for each request.** Even on the same computer a trip costs about 0.2 ms of processor time in the driver alone. With the database on another machine each also costs a network round trip, so 22 trips at 1 ms are 22 ms.
2. **The workspace's row stays locked over about ten trips** while money is held, and again while it is settled. That is why 16 requests from one workspace are slower than one at a time.
3. **Old tool results are searched again on every request.** In a long conversation `Format.turns` takes 16 ms, nearly all in one pattern in `signs.result`.
4. **One process uses one processor core**, however many the server has.

No task promises ten times. The table is measured again after each one, and that is the claim.

## Rules for every task

- Python and FastAPI as now. No new dependency. Do not edit files outside the task's list.
- Behaviour stays the same: same answers, headers, error codes, amounts, log rows and receipts. Never weaken, skip or delete a test.
- Money: a hold is made before anything is sent; the cap cannot be passed by requests at the same moment; an unknown cost counts in full. The workspace's row is always locked before the key's row.
- Never edit an applied migration. The next one is `0013`.
- Do not read `.env` files. Do not commit, push, start Docker, call a paid model or reach the internet.
- Code style as around it: short comments that say why, full types, 100 columns. Run `ruff format`, `ruff check` and `mypy` on what changed.
- Finish with a list of files changed, tests run with their real result, and anything left undone.

## Task A: hold and settle in one trip each

**Files:** `src/heimdall_api/ledger.py`, new `migrations/0013_one_trip.sql`, new `tests/test_one_trip.py`.

Move the statements of `Ledger.reserve` (with `_hold`, `_stay`, `_log`) into one PL/pgSQL function, `core.reserve(...)`, and those of `Ledger.settle` and `Ledger.settle_unknown` (with `_lock`, `_move`, `_charge`, `_mark_unknown`, `_end`) into `core.settle(...)`. Python calls each with a single `fetchrow` outside an explicit transaction, since one statement is a transaction by itself.

- Keep the public Python methods, their arguments and the exceptions they raise: `OverCap`, `OverKeyLimit`, `Suspended`, `KeyRevoked`, `TooManyRunning`, `KeyReused`, `StillRunning`, `OutcomeUnknown`, `ResponseExpired`, `LookupError`. Check refusals in the order the code has now.
- A refusal must leave no trace: no request row, no hold, no session or task change. In PL/pgSQL, raise an exception with its own SQLSTATE and map it in Python, so that everything rolls back. Do not return a code after rows were changed.
- Copy the SQL as it is, above all the key's period arithmetic in `_move` and the `signs` update in `_log`.
- `replace`, `release`, `sweep`, `correct` and `undo` may keep their Python helpers.

**New tests:** 50 requests at the same moment against a cap that fits 10 give exactly 10 holds and a correct balance; each refusal leaves every table unchanged; settling twice changes nothing; a period that rolls over between hold and settle counts as before.
**Must pass:** `test_one_trip.py`, `test_step1.py`, `test_keys.py`, `test_tasks.py`, `test_signs.py`.
**Target:** reserve and settle are one trip each.

## Task B: do not search old tool results again

**Files:** `src/heimdall_api/signs.py`, `tests/test_signs.py`.

An agent sends its whole history each time, so `signs.result` judges the same text again and again. Remember its answer.

- Keep a bounded least-recently-used memory of 50,000 entries. Its key is the full SHA-256 of the text plus `is_error`; its value is the `Step`. Never keep the text itself, in the key or elsewhere.
- Then make the first look cheaper: find out which part of `_FAILED` is slow and skip it with a quick check that can never change the answer.
- `Step` must stay immutable.

**New tests:** the same answer with a cold and a warm memory over at least 2,000 made-up texts, including the examples already in the file; the memory stays bounded; `is_error` true, false and missing are told apart; no kept value contains the text.
**Must pass:** `test_signs.py`, `test_units.py`, `test_any_agent.py`.
**Target:** `turns` under 3 ms on the second look at a 230 KB conversation, from 16 ms.

## Task C: read everything in two trips

**Files:** `src/heimdall_api/access.py`, `app.py`, `generate.py`, `preferences.py`, `tests/test_keys.py`, `tests/test_preferences.py`. Start after A is merged.

Today a model request asks separately for the key, one or two rate counts, the conversation, and the choices with the balance.

- First trip: check the key and count the request against both per-minute limits in one statement. Today's order holds: a wrong, paused or read-only key is refused before anything is counted. If either limit is full, count neither; today the key's count can go up although the workspace refuses, so say so in the report.
- Second trip: the conversation, the choices and the balance together.
- Nothing may be cached between requests. Revoking a key or lowering a cap works at once, and a test must prove it.
- Other paths that use a key keep `key_for` as it is.

**Must pass:** `test_keys.py`, `test_preferences.py`, `test_step1.py`, `test_step4.py`, `test_red_team.py`.
**Target:** two trips before the hold, from four or five.

## Task D: use every processor core

**Files:** `src/heimdall_api/__main__.py`, `config.py`, `app.py`, `README.md`, new `tests/test_workers.py`. Start after C is merged.

- New setting `HEIMDALL_WORKERS`, a whole number from 1 to 64, 1 unless set. More than one starts that many processes on the same port.
- Migrations and bookkeeping must be safe with several processes. Migrations already take a lock. Show that `keep_books` never settles a call twice.
- List in the report everything kept in one process's memory, such as which models are resting, and what happens when each process has its own.
- Say in the README that each process opens up to 10 database connections.

**New tests:** two processes, 200 requests, exact bill, cap never passed; stopping ends both processes.
**Target:** close to twice the requests a second with two workers on a computer with spare cores. This computer has two, shared with the database, so a lower figure here is expected and must be reported as it is.

## Order

A and B touch different files and run at the same time. C follows A, and D follows C.
