# Builder checklist

Run before handing over (seconds; needs `TEST_DATABASE_URL`), from `apps/api`:

    uv run --locked pytest tests/test_early_checks.py

- Migrations: never rewrite, backfill, index or scan a table that already holds rows; new files must pass the check or say `-- large-table-ok: <why>`.
- Patterns: every regular expression must stay linear on hostile text; never rescan from each start to the end.
- Reads: every new GET route is listed in the check; a list or total over many rows takes a turn (`pool.heavy`).
- Stored text: an answer is read back in one place, which checks the API key; test that a revoked key and another key get nothing.
- Start fixed-window rate tests with enough time left on the database clock for the entire burst.
- Timing tests: measure processor time or count calls, not the clock; a clock limit must be run alone (`uv run --locked pytest <file>::<test>`, nothing else running) before it is called a failure.
- "Can it be served": a warning or status about now counts used-up plans; a model list does not. Test both with one refused plan.
- Limits and skips: apply blocks as well as lists, and count or explain whatever is dropped.
- Changed an error code or message? `grep -rn` the old and new text in `apps/api/tests` and run those files.
- Provider errors, streamed or not, go through `calls._provider_error` (server key: our words and status only); database failures are `db.DB_ERRORS` answered by `db.busy_reply`.
- A database that is busy gives 503 with `Retry-After`, never 500; once a hold is placed, release it on `DB_ERRORS` too, not only on `ApiError` (`tests/test_busy_server.py`).
- A clean-up on a timer changes rows with `Database.batched` (`LIMIT`), never in one statement, and one failing step does not stop the next.
- A block holding a database connection passes it on (`conn=`) and never waits for a second one.
- "Used up" is about money or an allowance: check what costs nothing. A money check never leaves a running hold out; wait for it to go instead (`Ledger.replace`), and a price that was dropped or unknown is never free.
- Every reply is `no-store` (the guard adds it) except `/v1/catalog`; never name another `Cache-Control`.
- A provider's model list offers a format our connection does not declare? `tests/test_opencode_doors.py` fails; refresh `tests/recorded/` when a list changes, and wire the format rather than adding it to the skip list.
- A field or setting added to what is sent is in the form each connection accepts (`provider_fields.py`), or left out and named on the receipt; OpenRouter's names are not everyone's.
- A feature that works with a server key works with only the user's own connection; test with the shared list empty (`test_workspace_serving.py`).
- A model a list offers must not be left unusable without anyone knowing; `tests/test_hidden_offers.py` reports those two cards answer to (refresh `tests/recorded/offer_names.json`).
- A refusal rests the smallest thing it is about (one model, not its connection) and only a limit on the account is recorded against the account.
- A setting with several spellings (effort: `reasoning`, `reasoning_effort`, `output_config`) is filtered in every one, for every provider and format, in one table (`tests/test_provider_fields.py`).
- A provider rule taken from docs is checked against a real reply before we enforce it (docs said a negative OpenRouter balance refuses free models; it "may").
- A new provider or format is not done until one real call has passed; until then it is marked not proven.
- Compute holds from the final provider body. Count media bytes only where they are still present, including on retries.
- Rebuild every retry from the original request. Compare the prompt and tools across connections, including two translated attempts.
- Interleave two streaming tool calls in tests, both with indices and with IDs alone. Check each completed argument string.
- Validate translated replies before recording success. A malformed paid reply must settle with available usage or an unknown cost and leave no running hold.
- A provider finish marker alone cannot prove delivery. Test EOF, explicit errors followed by done, and disconnection before headers, including hold and receipt state.
- Test cached model lists and current availability during a cooldown and again after expiry without touching the offer or connection.
- Compare streamed and whole usage with the receipt. Use one token reader for totals, thinking and cache counts.
- Check document titles and context beside the content in user messages and nested tool results, for text and file inputs.
- Compare reported tool definitions, choice and parallel settings with the checked request at stream creation, completion and in whole replies.
- Check the outbound JSON for optional objects set to null. When null means absent, omit the field and test that the native provider receives no null.
