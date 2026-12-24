Finish Task C, "read everything in two trips" (`access.py`, `app.py`, `generate.py`, `preferences.py`, `tests/test_keys.py`, `tests/test_preferences.py`). The review found:

1. `_ADMIT_KEY` is one statement of about 60 lines that nobody can check by eye. Replace it with a PL/pgSQL function `core.admit_key(p_digest bytea)` in a new migration `0015_admit_key.sql` (0013 and 0014 belong to others; check that the runner accepts a gap). Plain steps in order: find the key; lock its workspace row; lock and read the key's row again, with the same conditions; stop if inactive, paused or read-only; check both limits; then add to both counts. The columns it returns stay as they are now. Compare its style with `core.period_start`.
2. `with_balance` holds the same query twice. Keep only the one with the conversation, given an empty list when there is none to look for, and check with EXPLAIN that an empty list does not scan the sessions.
3. `with_balance` turns a row into a dict that `generate.py` takes apart again. Return the saved conversation as a `Pin` together with the key it was found under, or None.
4. `Access.admit` is no longer called by the app. If only tests use it, remove it and move those tests to `admit_key`, checking the same things.
5. New tests: a KEY's own limit of 10 lets exactly 10 of 40 simultaneous requests in; a key revoked while requests are arriving is refused by every request that starts afterwards; a wrong key takes one trip and counts nothing.
6. Must pass: test_keys, test_preferences, test_step1, test_step4, test_red_team, test_crowd.
